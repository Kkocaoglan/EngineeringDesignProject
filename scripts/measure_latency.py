"""Canlı piyasa fiyat gecikmesi ölçüm betiği (K3 · görev 3.15 / Issue #95 & #139).

Çalışan backend'in `/stream` (SSE) akışını belirtilen süre boyunca (varsayılan 600 sn = 10 dk)
dinler ve her `quote` olayında:
- Her sembol için fiyat yaşını (`observed_at - quote.received_at`, ms) ve negatif saat kayması
  nedeniyle 0'a kırpılan örnek sayısını (`clamped_negative_samples`)
- SSE `quote` olayları arası teslim aralığını (`time.perf_counter()`, ms)
- Ayrı bir iş parçacığında periyodik `GET /markets` HTTP yanıt süresini (`time.perf_counter()`,
  ms) ve hata sayacını (`markets_errors`)
- Sonlu SSE okuma zaman aşımıyla (varsayılan 15 sn) akış kopuş/takılma sayacını (`sse_errors`)
- 5 sn (`QUOTE_STALE_SECONDS`) bayatlama eşiğini aşan örnek sayısını
ölçerek Markdown tablosu ve JSON özeti üretir.

Kullanım (docker compose up -d db backend çalışırken):
    python scripts/measure_latency.py --duration 600
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import threading
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

DEFAULT_BASE_URL = "http://127.0.0.1:8000"
DEFAULT_DURATION_SECONDS = 600
DEFAULT_STALE_THRESHOLD_MS = 5000.0
DEFAULT_SSE_READ_TIMEOUT_SECONDS = 15.0
DEFAULT_MARKETS_INTERVAL_SECONDS = 10.0


@dataclass(frozen=True)
class LatencySummary:
    count: int
    min_ms: float
    avg_ms: float
    p50_ms: float
    p95_ms: float
    p99_ms: float
    max_ms: float
    stale_breaches: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "count": self.count,
            "min_ms": round(self.min_ms, 2),
            "avg_ms": round(self.avg_ms, 2),
            "p50_ms": round(self.p50_ms, 2),
            "p95_ms": round(self.p95_ms, 2),
            "p99_ms": round(self.p99_ms, 2),
            "max_ms": round(self.max_ms, 2),
            "stale_breaches": self.stale_breaches,
        }


def parse_utc_timestamp(raw: str) -> datetime:
    """ISO-8601 UTC zaman damgasını timezone-aware UTC datetime'a çevirir."""
    dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def compute_quote_age_ms(received_at_iso: str, observed_at: datetime) -> tuple[float, bool]:
    """Fiyat yaşını (ms) ve negatif saat kayması nedeniyle 0'a kırpılıp kırpılmadığını döner."""
    rec = parse_utc_timestamp(received_at_iso)
    obs = (
        observed_at.replace(tzinfo=UTC)
        if observed_at.tzinfo is None
        else observed_at.astimezone(UTC)
    )
    raw_ms = (obs - rec).total_seconds() * 1000.0
    if raw_ms < 0.0:
        return 0.0, True
    return raw_ms, False


def parse_quote_age_ms(received_at_iso: str, observed_at: datetime) -> float:
    """Fiyatın alındığı andan gözlemlendiği ana kadar geçen süreyi (ms) hesaplar."""
    age_ms, _ = compute_quote_age_ms(received_at_iso, observed_at)
    return age_ms


def percentile(sorted_values: list[float], pct: float) -> float:
    """Sıralı örnek listesinden en yakın sıra (nearest-rank) yüzdelik değerini döner."""
    if not sorted_values:
        return 0.0
    if pct <= 0:
        return sorted_values[0]
    if pct >= 100:
        return sorted_values[-1]
    idx = math.ceil((pct / 100.0) * len(sorted_values)) - 1
    return sorted_values[max(0, min(idx, len(sorted_values) - 1))]


def summarize_samples(
    samples_ms: list[float],
    stale_threshold_ms: float = DEFAULT_STALE_THRESHOLD_MS,
) -> LatencySummary:
    """Ölçüm listesini (ms) özet istatistiklere dönüştürür."""
    if not samples_ms:
        return LatencySummary(
            count=0,
            min_ms=0.0,
            avg_ms=0.0,
            p50_ms=0.0,
            p95_ms=0.0,
            p99_ms=0.0,
            max_ms=0.0,
            stale_breaches=0,
        )
    ordered = sorted(samples_ms)
    total = sum(ordered)
    breaches = sum(1 for v in ordered if v > stale_threshold_ms)
    return LatencySummary(
        count=len(ordered),
        min_ms=ordered[0],
        avg_ms=total / len(ordered),
        p50_ms=percentile(ordered, 50),
        p95_ms=percentile(ordered, 95),
        p99_ms=percentile(ordered, 99),
        max_ms=ordered[-1],
        stale_breaches=breaches,
    )


def format_markdown_table(
    per_symbol: dict[str, LatencySummary],
    sse_interval: LatencySummary,
    markets_rtt: LatencySummary,
) -> str:
    """Ölçüm özetlerini rapora doğrudan yapıştırılabilir Markdown tablosuna çevirir."""
    lines = [
        "| Metrik / Sembol | Örnek | En İyi (ms) | Ortalama (ms) | p50 (ms) | p95 (ms) "
        "| p99 (ms) | En Kötü (ms) | >5 sn Aşım |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for sym in sorted(per_symbol):
        s = per_symbol[sym]
        lines.append(
            f"| `{sym}` fiyat yaşı | {s.count} | {s.min_ms:.1f} | {s.avg_ms:.1f} | "
            f"{s.p50_ms:.1f} | {s.p95_ms:.1f} | {s.p99_ms:.1f} | {s.max_ms:.1f} | "
            f"{s.stale_breaches} |"
        )
    lines.append(
        f"| SSE `quote` teslim aralığı | {sse_interval.count} | {sse_interval.min_ms:.1f} | "
        f"{sse_interval.avg_ms:.1f} | {sse_interval.p50_ms:.1f} | {sse_interval.p95_ms:.1f} | "
        f"{sse_interval.p99_ms:.1f} | {sse_interval.max_ms:.1f} | - |"
    )
    lines.append(
        f"| `GET /markets` HTTP yanıtı | {markets_rtt.count} | {markets_rtt.min_ms:.1f} | "
        f"{markets_rtt.avg_ms:.1f} | {markets_rtt.p50_ms:.1f} | {markets_rtt.p95_ms:.1f} | "
        f"{markets_rtt.p99_ms:.1f} | {markets_rtt.max_ms:.1f} | - |"
    )
    return "\n".join(lines)


def _markets_probe_worker(
    *,
    client: httpx.Client,
    interval_seconds: float,
    stop_event: threading.Event,
    probe_lock: threading.Lock,
    markets_rtts: list[float],
    error_counter: list[int],
) -> None:
    """Ayrı iş parçacığında periyodik GET /markets RTT ölçer; hataları sayıp devam eder."""
    while not stop_event.is_set():
        t0 = time.perf_counter()
        try:
            resp = client.get("/markets")
            resp.raise_for_status()
            rtt_ms = (time.perf_counter() - t0) * 1000.0
            with probe_lock:
                markets_rtts.append(rtt_ms)
        except httpx.HTTPError:
            with probe_lock:
                error_counter[0] += 1
        if stop_event.wait(interval_seconds):
            break


def measure_live(
    base_url: str,
    duration_seconds: float,
    stale_threshold_ms: float = DEFAULT_STALE_THRESHOLD_MS,
    *,
    sse_read_timeout_seconds: float = DEFAULT_SSE_READ_TIMEOUT_SECONDS,
    markets_interval_seconds: float = DEFAULT_MARKETS_INTERVAL_SECONDS,
    stream_transport: httpx.BaseTransport | None = None,
    probe_transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Çalışan backend'den SSE `quote` + ayrı iş parçacığında `/markets` gecikmelerini ölçer."""
    started_at = datetime.now(UTC)
    t_start = time.perf_counter()
    deadline = t_start + duration_seconds

    symbol_ages: dict[str, list[float]] = defaultdict(list)
    sse_intervals: list[float] = []
    probe_lock = threading.Lock()
    markets_rtts: list[float] = []
    markets_errors = [0]
    sse_errors = 0
    clamped_negative_samples = 0
    market_states: list[dict[str, Any]] = []
    quote_events = 0
    last_quote_perf: float | None = None

    probe_kwargs: dict[str, Any] = {"base_url": base_url, "timeout": 10.0}
    if probe_transport is not None:
        probe_kwargs["transport"] = probe_transport

    probe_client = httpx.Client(**probe_kwargs)
    ready_info: dict[str, Any] = {}
    stop_probe = threading.Event()
    probe_thread: threading.Thread | None = None
    try:
        try:
            ready_resp = probe_client.get("/ready")
            if ready_resp.status_code in (200, 503):
                ready_info = ready_resp.json()
        except (httpx.HTTPError, ValueError):
            ready_info = {}

        probe_thread = threading.Thread(
            target=_markets_probe_worker,
            kwargs={
                "client": probe_client,
                "interval_seconds": markets_interval_seconds,
                "stop_event": stop_probe,
                "probe_lock": probe_lock,
                "markets_rtts": markets_rtts,
                "error_counter": markets_errors,
            },
            daemon=True,
        )
        probe_thread.start()

        sse_timeout = httpx.Timeout(
            connect=10.0,
            read=sse_read_timeout_seconds,
            write=10.0,
            pool=10.0,
        )
        stream_kwargs: dict[str, Any] = {"base_url": base_url, "timeout": sse_timeout}
        if stream_transport is not None:
            stream_kwargs["transport"] = stream_transport

        try:
            with httpx.Client(**stream_kwargs) as stream_client:
                with stream_client.stream("GET", "/stream") as resp:
                    resp.raise_for_status()
                    current_event: str | None = None
                    for raw_line in resp.iter_lines():
                        now_perf = time.perf_counter()
                        if now_perf >= deadline:
                            break
                        if raw_line.startswith("event: "):
                            current_event = raw_line[7:].strip()
                            continue
                        if not raw_line.startswith("data: "):
                            continue

                        payload = json.loads(raw_line[6:])
                        if current_event == "market_status":
                            market_states.append(
                                {
                                    "observed_at": datetime.now(UTC).isoformat(timespec="seconds"),
                                    **payload,
                                }
                            )
                        elif current_event == "quote":
                            observed_at = datetime.now(UTC)
                            quote_events += 1
                            if last_quote_perf is not None:
                                sse_intervals.append((now_perf - last_quote_perf) * 1000.0)
                            last_quote_perf = now_perf

                            for item in payload:
                                sym = str(item["symbol"]).upper()
                                age_ms, clamped = compute_quote_age_ms(
                                    item["received_at"], observed_at
                                )
                                if clamped:
                                    clamped_negative_samples += 1
                                symbol_ages[sym].append(age_ms)
        except httpx.HTTPError:
            sse_errors += 1
    finally:
        stop_probe.set()
        if probe_thread is not None:
            probe_thread.join(timeout=11.0)
        probe_client.close()

    with probe_lock:
        markets_rtts_snapshot = list(markets_rtts)
        markets_errors_snapshot = markets_errors[0]

    ended_at = datetime.now(UTC)
    elapsed_seconds = round(time.perf_counter() - t_start, 2)

    per_symbol_summary = {
        sym: summarize_samples(vals, stale_threshold_ms=stale_threshold_ms)
        for sym, vals in sorted(symbol_ages.items())
    }
    all_ages = [v for vals in symbol_ages.values() for v in vals]
    overall_summary = summarize_samples(all_ages, stale_threshold_ms=stale_threshold_ms)
    sse_summary = summarize_samples(sse_intervals, stale_threshold_ms=stale_threshold_ms)
    rtt_summary = summarize_samples(markets_rtts_snapshot, stale_threshold_ms=stale_threshold_ms)

    return {
        "started_at_utc": started_at.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "ended_at_utc": ended_at.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "elapsed_seconds": elapsed_seconds,
        "base_url": base_url,
        "initial_ready": ready_info,
        "quote_events": quote_events,
        "clamped_negative_samples": clamped_negative_samples,
        "sse_errors": sse_errors,
        "markets_errors": markets_errors_snapshot,
        "market_status_events": market_states,
        "overall_quote_age": overall_summary.to_dict(),
        "per_symbol_quote_age": {sym: s.to_dict() for sym, s in per_symbol_summary.items()},
        "sse_quote_interval": sse_summary.to_dict(),
        "markets_http_rtt": rtt_summary.to_dict(),
        "markdown_table": format_markdown_table(per_symbol_summary, sse_summary, rtt_summary),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Canlı piyasa fiyat gecikmesi ölçüm betiği (3.15)")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="Backend temel adresi")
    parser.add_argument(
        "--duration",
        type=float,
        default=DEFAULT_DURATION_SECONDS,
        help="Ölçüm süresi (saniye, varsayılan 600 = 10 dk)",
    )
    parser.add_argument(
        "--stale-ms",
        type=float,
        default=DEFAULT_STALE_THRESHOLD_MS,
        help="Bayatlama eşiği (ms, varsayılan 5000)",
    )
    parser.add_argument(
        "--read-timeout",
        type=float,
        default=DEFAULT_SSE_READ_TIMEOUT_SECONDS,
        help="SSE okuma zaman aşımı (saniye, varsayılan 15)",
    )
    parser.add_argument(
        "--markets-interval",
        type=float,
        default=DEFAULT_MARKETS_INTERVAL_SECONDS,
        help="GET /markets yoklama aralığı (saniye, varsayılan 10)",
    )
    parser.add_argument("--out", type=Path, default=None, help="JSON özeti kaydetme yolu")
    args = parser.parse_args(argv)

    result = measure_live(
        base_url=args.base_url,
        duration_seconds=args.duration,
        stale_threshold_ms=args.stale_ms,
        sse_read_timeout_seconds=args.read_timeout,
        markets_interval_seconds=args.markets_interval,
    )
    print(result["markdown_table"])
    print(
        f"\nKırpılan negatif saat kayması: {result['clamped_negative_samples']} | "
        f"SSE hata: {result['sse_errors']} | /markets hata: {result['markets_errors']}"
    )
    print("\n=== ÖZET JSON ===")
    json_payload = {k: v for k, v in result.items() if k != "markdown_table"}
    print(json.dumps(json_payload, indent=2, ensure_ascii=False))
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
