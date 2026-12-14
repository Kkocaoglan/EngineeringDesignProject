"""Ayar doğrulama testleri (MARKET_SOURCE, FEE_RATE, PRICE_TOLERANCE, SECRET_KEY)."""

import logging
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.config import EXAMPLE_SECRET_KEY, Settings, get_settings

_VALID_DB = "postgresql+asyncpg://app:pass@localhost:5432/portfolio"
_VALID_SECRET = "a" * 32


def _make_settings(**overrides: object) -> Settings:
    kwargs: dict[str, object] = {
        "database_url": _VALID_DB,
        "secret_key": _VALID_SECRET,
    }
    kwargs.update(overrides)
    return Settings(_env_file=None, **kwargs)


async def test_valid_settings() -> None:
    s = _make_settings(
        market_source="replay",
        fee_rate=Decimal("0.001"),
        price_tolerance=Decimal("0.01"),
        quote_stale_seconds=5,
    )
    assert s.market_source == "replay"
    assert s.fee_rate == Decimal("0.001")
    assert s.price_tolerance == Decimal("0.01")
    assert s.quote_stale_seconds == 5

    zero_bounds = _make_settings(
        market_source="random",
        fee_rate=Decimal("0"),
        price_tolerance=Decimal("0"),
        quote_stale_seconds=1,
    )
    assert zero_bounds.fee_rate == Decimal("0")
    assert zero_bounds.price_tolerance == Decimal("0")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("LIVE", "live"), ("  Replay ", "replay"), ("RANDOM", "random")],
)
async def test_market_source_normalized(raw: str, expected: str) -> None:
    assert _make_settings(market_source=raw).market_source == expected


@pytest.mark.parametrize("source", ["lvie", "", "   ", "binance"])
async def test_invalid_market_source_rejected(source: str) -> None:
    with pytest.raises(ValidationError) as exc:
        _make_settings(market_source=source)
    assert exc.value.errors()[0]["loc"] == ("market_source",)


@pytest.mark.parametrize("fee_rate", [Decimal("1"), Decimal("1.5"), Decimal("-0.001")])
async def test_invalid_fee_rate_rejected(fee_rate: Decimal) -> None:
    with pytest.raises(ValidationError) as exc:
        _make_settings(fee_rate=fee_rate)
    assert exc.value.errors()[0]["loc"] == ("fee_rate",)


@pytest.mark.parametrize("tolerance", [Decimal("-0.01"), Decimal("1"), Decimal("1.5")])
async def test_invalid_price_tolerance_rejected(tolerance: Decimal) -> None:
    with pytest.raises(ValidationError) as exc:
        _make_settings(price_tolerance=tolerance)
    assert exc.value.errors()[0]["loc"] == ("price_tolerance",)


@pytest.mark.parametrize("seconds", [0, -5])
async def test_invalid_quote_stale_seconds_rejected(seconds: int) -> None:
    with pytest.raises(ValidationError) as exc:
        _make_settings(quote_stale_seconds=seconds)
    assert exc.value.errors()[0]["loc"] == ("quote_stale_seconds",)


async def test_short_secret_key_rejected() -> None:
    with pytest.raises(ValidationError) as exc:
        _make_settings(secret_key="a" * 31)
    assert exc.value.errors()[0]["loc"] == ("secret_key",)


async def test_short_secret_key_hidden_in_error() -> None:
    short_secret = "gizli-kisa-anahtar-123"
    with pytest.raises(ValidationError) as exc:
        _make_settings(secret_key=short_secret)
    assert exc.value.errors()[0]["loc"] == ("secret_key",)
    assert short_secret not in str(exc.value)


@pytest.mark.parametrize(
    "secret_key",
    [" " * 32, " " * 40, "\t\n " * 15, f"  {'a' * 30}  ", f"{' ' * 10}{'a' * 22}"],
)
async def test_whitespace_secret_key_rejected(secret_key: str) -> None:
    with pytest.raises(ValidationError) as exc:
        _make_settings(secret_key=secret_key)
    assert exc.value.errors()[0]["loc"] == ("secret_key",)


async def test_example_secret_key_warns_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.setenv("DATABASE_URL", _VALID_DB)
    monkeypatch.setenv("SECRET_KEY", EXAMPLE_SECRET_KEY)
    get_settings.cache_clear()
    try:
        with caplog.at_level(logging.WARNING, logger="app.config"):
            s1 = get_settings()
            s2 = get_settings()
        assert s1 is s2
        assert s1.secret_key == EXAMPLE_SECRET_KEY
        warnings = [
            r for r in caplog.records if r.name == "app.config" and r.levelno == logging.WARNING
        ]
        assert len(warnings) == 1
        assert "SECRET_KEY örnek değerde" in warnings[0].message
    finally:
        get_settings.cache_clear()


async def test_padded_example_secret_key_warns(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.setenv("DATABASE_URL", _VALID_DB)
    monkeypatch.setenv("SECRET_KEY", f"  {EXAMPLE_SECRET_KEY}  ")
    get_settings.cache_clear()
    try:
        with caplog.at_level(logging.WARNING, logger="app.config"):
            get_settings()
        warnings = [
            r for r in caplog.records if r.name == "app.config" and r.levelno == logging.WARNING
        ]
        assert len(warnings) == 1
        assert "SECRET_KEY örnek değerde" in warnings[0].message
    finally:
        get_settings.cache_clear()


async def test_non_example_secret_key_does_not_warn(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.setenv("DATABASE_URL", _VALID_DB)
    monkeypatch.setenv("SECRET_KEY", _VALID_SECRET)
    get_settings.cache_clear()
    try:
        with caplog.at_level(logging.WARNING, logger="app.config"):
            get_settings()
        warnings = [
            r for r in caplog.records if r.name == "app.config" and r.levelno == logging.WARNING
        ]
        assert warnings == []
    finally:
        get_settings.cache_clear()
