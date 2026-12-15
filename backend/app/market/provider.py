"""Piyasa verisi kaynağı arayüzü ve fiyat hafızası.

Binance adaptörü bu arayüzün arkasında durur; ileride REPLAY ve başka borsa adaptörleri de
aynı arayüzü uygulayıp buraya takılacak. Quote tipi K1'in sözleşmesidir (app.orders.quotes).
"""

import logging
from collections.abc import Callable
from typing import Protocol, runtime_checkable

from app.orders.quotes import Quote

logger = logging.getLogger(__name__)


@runtime_checkable
class MarketDataProvider(Protocol):
    @property
    def is_connected(self) -> bool:
        """Bağlantı açık ve veri akışı aktif mi?"""
        ...

    async def run(self) -> None:
        """Veri akışını dinler ve fiyat hafızasını günceller (iptal edilene kadar)."""
        ...

    def get_quote(self, symbol: str) -> Quote | None:
        """Sembolün son bilinen fiyatı; hiç gelmediyse None. Tazelik QuoteGuard'ın işi."""
        ...

    def snapshot(self) -> dict[str, Quote]:
        """Tüm sembollerin son fiyatları (kopya)."""
        ...


class QuoteStore:
    """Son fiyatlar bellekte: {symbol: Quote}. Tek süreç (uvicorn --workers 1) için yeterli."""

    def __init__(self, on_update: Callable[[Quote], None] | None = None) -> None:
        self._quotes: dict[str, Quote] = {}
        self._on_update = on_update

    def set_on_update(self, callback: Callable[[Quote], None] | None) -> None:
        """Opsiyonel fiyat dinleyicisini bağlar/kaldırır (ör. replay/random mum beslemesi)."""
        self._on_update = callback

    def update(self, quote: Quote) -> None:
        self._quotes[quote.symbol] = quote
        if self._on_update is not None:
            try:
                self._on_update(quote)
            except Exception as exc:
                logger.warning("QuoteStore dinleyicisinde hata: %r", exc, exc_info=True)

    def get(self, symbol: str) -> Quote | None:
        return self._quotes.get(symbol)

    def snapshot(self) -> dict[str, Quote]:
        return dict(self._quotes)

    def clear(self) -> None:
        self._quotes.clear()


_default_store = QuoteStore()


def get_quote_store() -> QuoteStore:
    """FastAPI bağımlılığı ve süreç içi paylaşılan fiyat hafızası."""
    return _default_store


def get_market_provider() -> MarketDataProvider:
    """FastAPI ve servisler için piyasa verisi sağlayıcısı.

    MARKET_SOURCE ayarına göre:
    - 'live': Binance WebSocket sağlayıcısı
    - 'replay': Kayıtlı fixture üzerinden oynatan ReplayProvider
    - 'random': İnternetsiz rastgele yürüyüş üreten RandomWalkProvider
    """
    from app.config import get_settings

    settings = get_settings()
    if settings.market_source == "replay":
        from app.market.replay import get_replay_provider

        return get_replay_provider()
    if settings.market_source == "random":
        from app.market.random_walk import get_random_walk_provider

        return get_random_walk_provider()
    from app.market.binance import get_binance_provider

    return get_binance_provider()
