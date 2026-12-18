"""Mum (kline) geçmişi ve canlı kline akışı (K3 · görev 3.10 & Issue #72).

- Açılışta her sembol için Binance REST `/api/v3/klines` üzerinden son 300 dakikalık 1m mum çekilir.
- Canlı akışta Binance combined WebSocket (`@kline_1m`) üzerinden açık mum güncellenir ve
  yeni dakika başladığında listeye eklenir.
- Kopma sonrası yeniden bağlanmada (veya açılışta ağ yokken ilk bağlantıda) kaçan dakikalar
  REST klines ile mevcut geçmişi kırpmadan birleştirilerek doldurulur.
- Tüm OHLC fiyatları Decimal(str(...)) ile okunur; asla float kullanılmaz.
- Tek süreçli mimari (uvicorn --workers 1) için bellek içi CandleStore yeterlidir; ek DB tablosu
  gerekmez.
"""

import asyncio
import json
import logging
import random
from collections.abc import Callable, Iterable, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
from websockets.asyncio.client import connect as ws_connect

from app.config import get_settings
from app.orders.quotes import Quote

logger = logging.getLogger(__name__)

FETCH_TIMEOUT = 10.0
OPEN_TIMEOUT = 10.0
PING_INTERVAL = 20.0
PING_TIMEOUT = 20.0
DEFAULT_CANDLE_LIMIT = 300
MAX_CANDLE_LIMIT = 500
DEFAULT_INTERVAL = "1m"


@dataclass(frozen=True)
class Candle:
    symbol: str
    open_time: datetime  # UTC
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal


def _ms_to_utc(ms: Any) -> datetime | None:
    """Milisaniye epoch tam sayısını UTC datetime'a çevirir (float kullanmadan)."""
    if isinstance(ms, bool) or not isinstance(ms, int) or ms < 0:
        return None
    try:
        return datetime.fromtimestamp(ms // 1000, tz=UTC) + timedelta(milliseconds=ms % 1000)
    except (OverflowError, OSError, ValueError):
        return None


def _parse_ohlc(
    symbol: str,
    open_time_ms: Any,
    raw_open: Any,
    raw_high: Any,
    raw_low: Any,
    raw_close: Any,
) -> Candle | None:
    """Ortak OHLC doğrulaması: sonlu, pozitif ve low <= open/close <= high olmalı."""
    open_time = _ms_to_utc(open_time_ms)
    if open_time is None:
        logger.warning("%s: geçersiz mum zaman damgası (%r), atlandı", symbol, open_time_ms)
        return None
    try:
        o = Decimal(str(raw_open))
        h = Decimal(str(raw_high))
        lo = Decimal(str(raw_low))
        c = Decimal(str(raw_close))
    except (ValueError, TypeError, ArithmeticError):
        logger.warning("%s: okunamayan mum OHLC değeri, atlandı", symbol)
        return None

    if not all(v.is_finite() for v in (o, h, lo, c)):
        logger.warning("%s: sonlu olmayan mum değeri, atlandı", symbol)
        return None
    if o <= 0 or h <= 0 or lo <= 0 or c <= 0:
        logger.warning("%s: pozitif olmayan mum fiyatı, atlandı", symbol)
        return None
    if lo > h or not (lo <= o <= h) or not (lo <= c <= h):
        logger.warning(
            "%s: tutarsız mum OHLC (o=%s h=%s l=%s c=%s), atlandı", symbol, o, h, lo, c
        )
        return None
    return Candle(symbol=symbol.upper(), open_time=open_time, open=o, high=h, low=lo, close=c)


def parse_rest_klines(symbol: str, payload: Any) -> list[Candle]:
    """Binance REST `/api/v3/klines` dizisini Candle listesine çevirir."""
    if not isinstance(payload, list):
        logger.warning("%s: klines cevabı liste değil, atlandı", symbol)
        return []

    sym = symbol.upper()
    candles: list[Candle] = []
    for row in payload:
        if not isinstance(row, list) or len(row) < 5:
            logger.warning("%s: eksik kline satırı atlandı", sym)
            continue
        candle = _parse_ohlc(sym, row[0], row[1], row[2], row[3], row[4])
        if candle is not None:
            candles.append(candle)
    candles.sort(key=lambda c: c.open_time)
    return candles


def kline_stream_url(
    base_url: str, symbols: Sequence[str], interval: str = DEFAULT_INTERVAL
) -> str:
    """wss://.../stream?streams=btcusdt@kline_1m/ethusdt@kline_1m"""
    streams = "/".join(f"{symbol.lower()}@kline_{interval}" for symbol in symbols)
    return f"{base_url.rstrip('/')}/stream?streams={streams}"


def parse_kline_message(
    raw: str | bytes,
    allowed: set[str] | None = None,
    interval: str = DEFAULT_INTERVAL,
) -> Candle | None:
    """Binance combined stream `@kline_1m` mesajını Candle'a çevirir; bozuksa None."""
    try:
        envelope = json.loads(raw)
        if not isinstance(envelope, dict):
            return None
        data = envelope["data"]
        if not isinstance(data, dict) or data.get("e") != "kline":
            return None
        k = data["k"]
        if not isinstance(k, dict):
            return None
        symbol = str(k.get("s") or data.get("s") or "").upper()
        if not symbol:
            return None
        if interval and k.get("i") != interval:
            return None
    except (ValueError, KeyError, TypeError):
        logger.warning("Okunamayan kline mesajı atlandı")
        return None

    if allowed is not None and symbol not in allowed:
        return None

    return _parse_ohlc(
        symbol=symbol,
        open_time_ms=k.get("t"),
        raw_open=k.get("o"),
        raw_high=k.get("h"),
        raw_low=k.get("l"),
        raw_close=k.get("c"),
    )


class CandleStore:
    """Sembol başına son mumları bellekte tutar (open_time artan sırada)."""

    def __init__(self, max_candles: int = MAX_CANDLE_LIMIT) -> None:
        self._max_candles = max(1, int(max_candles))
        self._candles: dict[str, dict[datetime, Candle]] = {}

    def _trim(self, by_time: dict[datetime, Candle]) -> dict[datetime, Candle]:
        if len(by_time) <= self._max_candles:
            return by_time
        ordered_times = sorted(by_time.keys())[-self._max_candles :]
        return {t: by_time[t] for t in ordered_times}

    def set_candles(self, symbol: str, candles: Iterable[Candle]) -> None:
        sym = symbol.upper()
        by_time: dict[datetime, Candle] = {}
        for candle in candles:
            by_time[candle.open_time] = candle
        self._candles[sym] = self._trim(by_time)

    def merge_candles(
        self,
        symbol: str,
        candles: Iterable[Candle],
        preserve_live: set[datetime] | None = None,
    ) -> datetime | None:
        """Gelen mumları mevcut geçmişi silmeden/kırpmadan birleştirir; en yeni open_time döner.

        `preserve_live` verilirse, REST'in en son (açık) dakikası canlı WS'ten bu oturumda zaten
        alındıysa o açık mum REST'in daha eski anlık görüntüsüyle ezilmez; önceki (kapanmış)
        dakikalar her zaman REST ile güncellenir.
        """
        incoming = list(candles)
        if not incoming:
            return None
        sym = symbol.upper()
        by_time = self._candles.setdefault(sym, {})
        latest_open = max(c.open_time for c in incoming)
        for candle in incoming:
            if (
                preserve_live
                and candle.open_time == latest_open
                and candle.open_time in preserve_live
                and candle.open_time in by_time
            ):
                continue
            by_time[candle.open_time] = candle
        if len(by_time) > self._max_candles:
            self._candles[sym] = self._trim(by_time)
        return latest_open

    def upsert(self, candle: Candle) -> None:
        sym = candle.symbol.upper()
        by_time = self._candles.setdefault(sym, {})
        by_time[candle.open_time] = candle
        if len(by_time) > self._max_candles:
            self._candles[sym] = self._trim(by_time)

    def update_from_quote(self, quote: Quote) -> Candle:
        """Replay/random modlarında akan Quote (bid) fiyatından 1 dakikalık OHLC mum üretir."""
        sym = quote.symbol.upper()
        received = quote.received_at
        if received.tzinfo is None:
            received = received.replace(tzinfo=UTC)
        open_time = received.astimezone(UTC).replace(second=0, microsecond=0)
        price = quote.bid
        existing = self._candles.get(sym, {}).get(open_time)
        if existing is None:
            candle = Candle(
                symbol=sym,
                open_time=open_time,
                open=price,
                high=price,
                low=price,
                close=price,
            )
        else:
            candle = Candle(
                symbol=sym,
                open_time=open_time,
                open=existing.open,
                high=max(existing.high, price),
                low=min(existing.low, price),
                close=price,
            )
        self.upsert(candle)
        return candle

    def get_candles(self, symbol: str, limit: int = DEFAULT_CANDLE_LIMIT) -> list[Candle]:
        sym = symbol.upper()
        by_time = self._candles.get(sym)
        if not by_time or limit <= 0:
            return []
        ordered = [by_time[t] for t in sorted(by_time.keys())]
        return ordered[-limit:]

    def has_candles(self, symbol: str) -> bool:
        return bool(self._candles.get(symbol.upper()))

    def clear(self) -> None:
        self._candles.clear()


async def fetch_klines(
    symbol: str,
    limit: int = DEFAULT_CANDLE_LIMIT,
    interval: str = DEFAULT_INTERVAL,
    client: httpx.AsyncClient | None = None,
) -> list[Candle]:
    """Tek sembol için Binance REST klines geçmişini çeker."""
    url = f"{get_settings().binance_rest_url.rstrip('/')}/api/v3/klines"
    params = {"symbol": symbol.upper(), "interval": interval, "limit": limit}
    if client is None:
        async with httpx.AsyncClient() as own_client:
            response = await own_client.get(url, params=params, timeout=FETCH_TIMEOUT)
    else:
        response = await client.get(url, params=params, timeout=FETCH_TIMEOUT)
    response.raise_for_status()
    return parse_rest_klines(symbol, response.json())


async def sync_candles_with_watermarks(
    symbols: Sequence[str] | None = None,
    limit: int = DEFAULT_CANDLE_LIMIT,
    interval: str = DEFAULT_INTERVAL,
    store: CandleStore | None = None,
    client: httpx.AsyncClient | None = None,
    preserve_live_by_symbol: dict[str, set[datetime]] | None = None,
    watermarks_out: dict[str, datetime] | None = None,
) -> dict[str, datetime]:
    """Semboller için mum geçmişini REST'ten çekip birleştirir.

    Yalnızca REST'ten başarıyla güncellenen sembollerin en yeni `open_time` değerini
    (watermark) sözlük olarak döner; başarısız semboller için watermark üretilmez.
    `watermarks_out` verilirse her sembolün watermark'ı `merge_candles()` biter bitmez
    diğer sembolleri beklemeden hemen yazılır.
    """
    settings = get_settings()
    target_symbols = [s.upper() for s in (symbols if symbols is not None else settings.symbol_list)]
    target_store = store if store is not None else get_candle_store()

    async def _load_one(sym: str, http_client: httpx.AsyncClient) -> tuple[str, datetime | None]:
        try:
            candles = await fetch_klines(sym, limit=limit, interval=interval, client=http_client)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            logger.warning("%s mum geçmişi alınamadı: %r", sym, exc)
            return sym, None
        if not candles:
            logger.warning("%s için hiç geçerli mum dönmedi, mevcut geçmiş korundu", sym)
            return sym, None
        preserve_live = preserve_live_by_symbol.get(sym) if preserve_live_by_symbol else None
        latest_open = target_store.merge_candles(sym, candles, preserve_live=preserve_live)
        if latest_open is not None and watermarks_out is not None:
            watermarks_out[sym] = latest_open
        return sym, latest_open

    if client is None:
        async with httpx.AsyncClient() as own_client:
            results = await asyncio.gather(*(_load_one(sym, own_client) for sym in target_symbols))
    else:
        results = await asyncio.gather(*(_load_one(sym, client) for sym in target_symbols))

    watermarks = {sym: latest for sym, latest in results if latest is not None}
    logger.info("Mum geçmişi yüklendi: %d/%d sembol", len(watermarks), len(target_symbols))
    return watermarks


async def sync_candles(
    symbols: Sequence[str] | None = None,
    limit: int = DEFAULT_CANDLE_LIMIT,
    interval: str = DEFAULT_INTERVAL,
    store: CandleStore | None = None,
    client: httpx.AsyncClient | None = None,
) -> int:
    """Tüm semboller için 300 dakikalık 1m mum geçmişini yükleyip mevcut hafızayla birleştirir.

    Binance'e ulaşılamazsa hata fırlatmaz; mevcut geçmiş korunur ve uygulama devam eder.
    Başarıyla güncellenen sembol sayısını döner.
    """
    watermarks = await sync_candles_with_watermarks(
        symbols=symbols,
        limit=limit,
        interval=interval,
        store=store,
        client=client,
    )
    return len(watermarks)


class BinanceKlineStream:
    """Binance `@kline_1m` combined WebSocket akışı (yeniden bağlanma + boşluk doldurma)."""

    def __init__(
        self,
        symbols: Sequence[str] | None = None,
        ws_url: str | None = None,
        interval: str = DEFAULT_INTERVAL,
        store: CandleStore | None = None,
        connect: Callable[..., Any] = ws_connect,
        http_client: httpx.AsyncClient | None = None,
        backfill_if_empty: bool = False,
    ) -> None:
        settings = get_settings()
        self._symbols = [s.upper() for s in (symbols or settings.symbol_list)]
        self._interval = interval
        self._url = kline_stream_url(ws_url or settings.binance_ws_url, self._symbols, interval)
        self._store = store if store is not None else get_candle_store()
        self._connect = connect
        self._http_client = http_client
        self._backfill_if_empty = backfill_if_empty
        self._connected = False
        self._connect_count = 0
        self._had_connect_failure = False

    @property
    def is_connected(self) -> bool:
        return self._connected

    def _should_backfill(self) -> bool:
        if self._connect_count > 1 or self._had_connect_failure:
            return True
        if self._backfill_if_empty and any(
            not self._store.has_candles(sym) for sym in self._symbols
        ):
            return True
        return False

    async def _backfill_gap(
        self,
        watermarks: dict[str, datetime],
        live_open_times: dict[str, set[datetime]],
    ) -> None:
        """Kaçan dakikaları arka planda REST klines ile doldurur; hata sağlıklı WS'yi koparmaz.

        Watermark yalnızca REST'ten başarıyla güncellenen sembollerin `merge_candles()` dönüşünden
        yazılır; böylece başarısız sembollerde eski mumdan sahte watermark üretilmez.
        """
        try:
            await sync_candles_with_watermarks(
                symbols=self._symbols,
                limit=DEFAULT_CANDLE_LIMIT,
                interval=self._interval,
                store=self._store,
                client=self._http_client,
                preserve_live_by_symbol=live_open_times,
                watermarks_out=watermarks,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(
                "Kline boşluk doldurma başarısız, sağlıklı WS akışı sürüyor: %r",
                exc,
                exc_info=True,
            )

    async def run(self) -> None:
        """Tek oturum: bağlan, gerekirse arka planda boşluğu doldur ve kline mesajlarını dinle."""
        allowed = set(self._symbols)
        backfill_task: asyncio.Task[None] | None = None
        try:
            async with self._connect(
                self._url,
                open_timeout=OPEN_TIMEOUT,
                ping_interval=PING_INTERVAL,
                ping_timeout=PING_TIMEOUT,
            ) as websocket:
                self._connected = True
                self._connect_count += 1
                logger.info(
                    "Binance kline (%s) akışı kuruldu: %s",
                    self._interval,
                    ", ".join(self._symbols),
                )
                watermarks: dict[str, datetime] = {}
                live_open_times: dict[str, set[datetime]] = {}
                if self._should_backfill():
                    logger.info(
                        "Kline geçmişi arka planda REST ile birleştirilerek dolduruluyor..."
                    )
                    backfill_task = asyncio.create_task(
                        self._backfill_gap(watermarks, live_open_times)
                    )
                self._had_connect_failure = False

                try:
                    async for raw in websocket:
                        candle = parse_kline_message(raw, allowed=allowed, interval=self._interval)
                        if candle is None:
                            continue
                        # Dakika sınırı yarışı: kuyrukta kalmış eski dakikanın karesi REST'in
                        # kapanmış/kesin mumunu ezemez.
                        min_open = watermarks.get(candle.symbol)
                        if min_open is not None and candle.open_time < min_open:
                            continue
                        if backfill_task is not None and not backfill_task.done():
                            live_open_times.setdefault(candle.symbol, set()).add(candle.open_time)
                        self._store.upsert(candle)
                finally:
                    if backfill_task is not None and not backfill_task.done():
                        backfill_task.cancel()
                        with suppress(asyncio.CancelledError):
                            await backfill_task
        finally:
            self._connected = False

    async def run_forever(
        self,
        base_delay: float = 1.0,
        max_delay: float = 30.0,
        max_retries: int | None = None,
    ) -> None:
        """Kopunca üstel bekleme (1, 2, 4... maks 30 sn + jitter) ile yeniden bağlanır."""
        attempt = 0
        while True:
            try:
                await self.run()
                attempt = 0
                logger.warning("Binance kline WebSocket kapandı, tekrar bağlanılıyor...")
            except asyncio.CancelledError:
                self._connected = False
                raise
            except Exception as exc:
                self._had_connect_failure = True
                logger.warning("Binance kline WebSocket hatası: %r", exc)
            finally:
                self._connected = False

            if max_retries is not None and attempt >= max_retries:
                break

            backoff = min(base_delay * (2**attempt), max_delay)
            jitter = random.uniform(0.0, min(1.0, backoff * 0.1))
            delay = backoff + jitter
            attempt += 1
            logger.info(
                "Kline yeniden bağlanılıyor: %d. deneme, %.2fs bekleniyor...", attempt, delay
            )
            await asyncio.sleep(delay)


_default_candle_store = CandleStore()
_global_kline_stream: BinanceKlineStream | None = None


def get_candle_store() -> CandleStore:
    """FastAPI bağımlılığı ve süreç içi paylaşılan mum hafızası."""
    return _default_candle_store


def get_kline_stream() -> BinanceKlineStream:
    global _global_kline_stream
    if _global_kline_stream is None:
        _global_kline_stream = BinanceKlineStream(
            store=get_candle_store(),
            backfill_if_empty=True,
        )
    return _global_kline_stream
