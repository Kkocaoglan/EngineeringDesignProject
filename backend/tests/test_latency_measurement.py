"""Gecikme ölçüm betiği (scripts/measure_latency.py) birim testleri (K3 · görev 3.15 / #95).

Tamamen internetsiz ve deterministiktir; canlı Binance ya da çalışan backend gerektirmez.
"""

import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.measure_latency import (  # noqa: E402
    format_markdown_table,
    parse_quote_age_ms,
    percentile,
    summarize_samples,
)


def test_parse_quote_age_ms_handles_z_suffix_and_negative_skew_clamp():
    obs = datetime(2026, 12, 15, 11, 0, 1, 250000, tzinfo=UTC)
    assert parse_quote_age_ms("2026-12-15T11:00:00.000Z", obs) == 1250.0
    # Küçük saat kayması (received_at > observed_at) negatif değil 0.0 ms döner
    assert parse_quote_age_ms("2026-12-15T11:00:02.000Z", obs) == 0.0
    # Naive timestamp UTC kabul edilir
    assert parse_quote_age_ms("2026-12-15T11:00:00.750", obs) == 500.0


def test_percentile_and_summarize_samples_empty_and_populated():
    empty = summarize_samples([])
    assert empty.count == 0
    assert empty.avg_ms == 0.0
    assert empty.max_ms == 0.0
    assert empty.stale_breaches == 0
    assert percentile([], 95) == 0.0

    # 10 örnek: 100..900 ms + 1 adet 5500 ms (5 sn eşiğini aşan)
    samples = [100.0, 200.0, 300.0, 400.0, 500.0, 600.0, 700.0, 800.0, 900.0, 5500.0]
    summary = summarize_samples(samples, stale_threshold_ms=5000.0)
    assert summary.count == 10
    assert summary.min_ms == 100.0
    assert summary.avg_ms == 1000.0
    assert summary.p50_ms == 500.0
    assert summary.p95_ms == 5500.0
    assert summary.p99_ms == 5500.0
    assert summary.max_ms == 5500.0
    assert summary.stale_breaches == 1


def test_format_markdown_table_contains_symbols_and_headers():
    per_symbol = {
        "BTCUSDT": summarize_samples([120.0, 240.0, 360.0]),
        "ETHUSDT": summarize_samples([200.0, 400.0]),
    }
    sse = summarize_samples([1000.0, 1005.0])
    rtt = summarize_samples([4.2, 6.8])
    table = format_markdown_table(per_symbol, sse, rtt)
    assert "| `BTCUSDT` fiyat yaşı | 3 |" in table
    assert "| `ETHUSDT` fiyat yaşı | 2 |" in table
    assert "SSE `quote` teslim aralığı" in table
    assert "`GET /markets` HTTP yanıtı" in table
