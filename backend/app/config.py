"""Tüm ayarlar .env'den okunur. Kodun içine ayar gömülmez."""

import logging
from decimal import Decimal
from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ALLOWED_MARKET_SOURCES = frozenset({"live", "replay", "random"})
EXAMPLE_SECRET_KEY = "bunu-degistir-en-az-32-karakter-rastgele-deger"
MIN_SECRET_KEY_LENGTH = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        extra="ignore",
        hide_input_in_errors=True,
    )

    database_url: str
    secret_key: str
    frontend_origin: str = "http://localhost:5173"
    cookie_secure: bool = False
    session_max_age_seconds: int = 7 * 24 * 3600

    starting_cash: Decimal = Decimal("10000")
    fee_rate: Decimal = Decimal("0.001")
    price_tolerance: Decimal = Decimal("0.01")
    symbols: str = (
        "BTCUSDT,ETHUSDT,BNBUSDT,XRPUSDT,SOLUSDT,"
        "DOGEUSDT,TRXUSDT,ADAUSDT,LINKUSDT,LTCUSDT,AVAXUSDT,NEARUSDT"
    )
    market_source: str = "live"
    binance_rest_url: str = "https://data-api.binance.vision"
    binance_ws_url: str = "wss://data-stream.binance.vision"
    quote_stale_seconds: int = 5

    # İstek sınırları (IP'ye göre değil): giriş e-posta başına, kayıt genel, emir hesap başına
    login_attempts_per_minute: int = 5
    registrations_per_minute: int = 20
    orders_per_second: int = 5
    max_body_bytes: int = Field(default=65536, gt=0)  # 64 KiB

    # Testlerde "null": her istek kendi bağlantısını açar (event loop sorunlarını önler)
    db_pool: str = "default"

    @field_validator("market_source")
    @classmethod
    def _validate_market_source(cls, v: str) -> str:
        normalized = v.strip().lower()
        if normalized not in ALLOWED_MARKET_SOURCES:
            allowed = ", ".join(sorted(ALLOWED_MARKET_SOURCES))
            raise ValueError(f"MARKET_SOURCE şunlardan biri olmalı: {allowed}")
        return normalized

    @field_validator("fee_rate", "price_tolerance")
    @classmethod
    def _validate_ratio(cls, v: Decimal) -> Decimal:
        if not (Decimal("0") <= v < Decimal("1")):
            raise ValueError("Değer 0 ile 1 arasında olmalı (0 dahil, 1 hariç)")
        return v

    @field_validator("quote_stale_seconds")
    @classmethod
    def _validate_quote_stale_seconds(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("QUOTE_STALE_SECONDS 0'dan büyük olmalı")
        return v

    @field_validator("secret_key")
    @classmethod
    def _validate_secret_key(cls, v: str) -> str:
        if len(v.strip()) < MIN_SECRET_KEY_LENGTH:
            raise ValueError(f"SECRET_KEY en az {MIN_SECRET_KEY_LENGTH} karakter olmalı")
        return v

    @property
    def symbol_list(self) -> list[str]:
        """SYMBOLS=BTCUSDT,ETHUSDT → ["BTCUSDT", "ETHUSDT"]"""
        return [s.strip().upper() for s in self.symbols.split(",") if s.strip()]


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if settings.secret_key.strip() == EXAMPLE_SECRET_KEY:
        logging.getLogger("app.config").warning(
            "SECRET_KEY örnek değerde, yayında mutlaka değiştirin"
        )
    return settings
