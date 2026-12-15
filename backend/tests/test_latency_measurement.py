"""Gecikme ölçüm betiği (scripts/measure_latency.py) birim testleri (K3 · #95 & #139).

Tamamen internetsiz ve deterministiktir; canlı Binance ya da çalışan backend gerektirmez.
"""

import json
import sys
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.measure_latency import (  # noqa: E402
    compute_quote_age_ms,
    format_markdown_table,
    measure_live,
    parse_quote_age_ms,
    percentile,
    summarize_samples,
)


def test_parse_quote_age_ms_handles_z_suffix_and_reports_negative_skew_clamp():
    obs = datetime(2026, 12, 15, 11, 0, 1, 250000, tzinfo=UTC)
    assert parse_quote_age_ms("2026-12-15T11:00:00.000Z", obs) == 1250.0
    assert compute_quote_age_ms("2026-12-15T11:00:00.000Z", obs) == (1250.0, False)
    # Küçük saat kayması (received_at > observed_at) 0.0 ms döner ve clamped=True bildirir
    assert compute_quote_age_ms("2026-12-15T11:00:02.000Z", obs) == (0.0, True)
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


def test_measure_live_with_mock_transport_tracks_clamps_and_markets_errors():
    """measure_live() internetsiz MockTransport ile SSE olaylarını okur, ayrı iş parçacığında
    /markets hatalarını sayıp ölçümü düşürmez ve negatif saat kaymasını raporlar."""
    now = datetime.now(UTC)
    past_iso = (now - timedelta(milliseconds=150)).isoformat().replace("+00:00", "Z")
    future_iso = (now + timedelta(seconds=5)).isoformat().replace("+00:00", "Z")

    sse_body = (
        'event: market_status\n'
        'data: {"state":"HEALTHY","source":"live","symbols_closed":[]}\n\n'
        f'event: quote\n'
        f'data: {json.dumps([{"symbol": "BTCUSDT", "received_at": past_iso}])}\n\n'
        f'event: quote\n'
        f'data: {json.dumps([{"symbol": "BTCUSDT", "received_at": future_iso}])}\n\n'
    )

    markets_calls = 0
    two_probes_done = threading.Event()

    def probe_handler(request: httpx.Request) -> httpx.Response:
        nonlocal markets_calls
        if request.url.path == "/ready":
            return httpx.Response(200, json={"db": "ok", "market": "HEALTHY", "symbols_open": 1})
        if request.url.path == "/markets":
            markets_calls += 1
            if markets_calls == 1:
                return httpx.Response(503, json={"error": {"code": "TEMP"}})
            two_probes_done.set()
            return httpx.Response(200, json=[{"symbol": "BTCUSDT"}])
        return httpx.Response(404)

    def stream_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/stream"
        # Deterministik: yoklama iş parçacığı en az bir 503 + bir 200 görene kadar bekle
        assert two_probes_done.wait(timeout=2.0)
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=sse_body.encode("utf-8"),
        )

    result = measure_live(
        base_url="http://mock.local",
        duration_seconds=5.0,
        sse_read_timeout_seconds=1.0,
        markets_interval_seconds=0.01,
        stream_transport=httpx.MockTransport(stream_handler),
        probe_transport=httpx.MockTransport(probe_handler),
    )

    assert result["initial_ready"] == {"db": "ok", "market": "HEALTHY", "symbols_open": 1}
    assert result["quote_events"] == 2
    assert result["clamped_negative_samples"] == 1
    assert result["sse_errors"] == 0
    assert result["markets_errors"] >= 1
    assert result["markets_http_rtt"]["count"] >= 1
    assert result["per_symbol_quote_age"]["BTCUSDT"]["count"] == 2
    assert len(result["market_status_events"]) == 1


def test_measure_live_handles_sse_read_timeout_without_hanging():
    """SSE okuma zaman aşımında betik sonsuza dek takılmaz, sse_errors=1 ile özet döner."""

    def timeout_stream(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("stream stalled")

    def ok_probe(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/ready":
            return httpx.Response(200, json={"db": "ok", "market": "HEALTHY", "symbols_open": 5})
        return httpx.Response(200, json=[])

    result = measure_live(
        base_url="http://mock.local",
        duration_seconds=5.0,
        sse_read_timeout_seconds=0.2,
        markets_interval_seconds=0.5,
        stream_transport=httpx.MockTransport(timeout_stream),
        probe_transport=httpx.MockTransport(ok_probe),
    )

    assert result["sse_errors"] == 1
    assert result["quote_events"] == 0
    assert result["markets_errors"] == 0
