import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text

from app.account.router import router as account_router
from app.alerts.router import router as alerts_router
from app.auth.router import router as auth_router
from app.config import Settings, get_settings
from app.db import engine
from app.errors import AppError, app_error_handler, validation_error_handler
from app.market.binance import get_binance_provider
from app.market.candles import get_candle_store, get_kline_stream, sync_candles
from app.market.clock import Clock, SystemClock
from app.market.exchange_info import sync_assets
from app.market.guard import QuoteGuard, configure_quote_guard, get_quote_guard, reset_quote_guard
from app.market.provider import QuoteStore, get_quote_store
from app.market.router import router as market_router
from app.middleware import BodySizeLimitMiddleware
from app.orders.router import router as orders_router
from app.portfolio.router import router as portfolio_router
from app.portfolio.snapshots import run_snapshot_loop
from app.stream.router import router as stream_router
from app.triggers.engine import run_trigger_loop

settings = get_settings()

# Uygulama logları (app.* — ör. emir karar logu, Binance bağlantısı) konsola yazılsın.
_app_log = logging.getLogger("app")
if not _app_log.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    _app_log.addHandler(_handler)
    _app_log.setLevel(logging.INFO)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Açılışta borsa kurallarını (exchangeInfo → assets) günceller ve piyasa verisini başlatır.
    Binance'e ulaşılamazsa sync_assets hata vermez, tablodaki son değerlerle devam edilir."""
    await sync_assets()
    market_task = None
    kline_task = None
    provider = None
    if settings.market_source == "live":
        await sync_candles()
        provider = get_binance_provider()
        market_task = asyncio.create_task(provider.run_forever())
        kline_task = asyncio.create_task(get_kline_stream().run_forever())
    elif settings.market_source == "replay":
        from app.market.replay import get_replay_provider

        get_quote_store().set_on_update(get_candle_store().update_from_quote)
        provider = get_replay_provider()
        provider.load_snapshot()
        market_task = asyncio.create_task(provider.run_forever())
    elif settings.market_source == "random":
        from app.market.random_walk import get_random_walk_provider

        get_quote_store().set_on_update(get_candle_store().update_from_quote)
        provider = get_random_walk_provider()
        provider.load_snapshot()
        market_task = asyncio.create_task(provider.run_forever())
    if provider is not None:
        configure_quote_guard(
            store=get_quote_store(),
            stale_seconds=settings.quote_stale_seconds,
            symbols=settings.symbol_list,
            provider=provider,
            source=settings.market_source,
        )
    snapshot_task = asyncio.create_task(run_snapshot_loop())
    trigger_task = asyncio.create_task(run_trigger_loop())
    try:
        yield
    finally:
        get_quote_store().set_on_update(None)
        reset_quote_guard()
        for task in (market_task, kline_task, snapshot_task, trigger_task):
            if task is not None:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task


app = FastAPI(title="Sanal Portföy API", version="0.1.0", lifespan=lifespan)

# Middleware sırası (dıştan içe): origin_check → CORSMiddleware → BodySizeLimitMiddleware.
# Böylece 413 cevapları CORS başlığı alır, yabancı Origin'ler gövde okunmadan 403 döner.
app.add_middleware(BodySizeLimitMiddleware, max_body_bytes=settings.max_body_bytes)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(RequestValidationError, validation_error_handler)

_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@app.middleware("http")
async def origin_check(request: Request, call_next):
    """Basit CSRF koruması: tarayıcıdan gelen durum değiştiren istekte Origin bizim site olmalı.
    Origin başlığı yoksa (curl, testler) geçer; tarayıcılar POST'ta Origin gönderir.
    Backend'in kendi adresi de (http://localhost:8000/docs) izinlidir."""
    origin = request.headers.get("origin")
    own_origin = f"{request.url.scheme}://{request.headers.get('host', '')}"  # /docs sayfası
    allowed = {settings.frontend_origin, own_origin}
    if request.method in _UNSAFE_METHODS and origin and origin not in allowed:
        return JSONResponse(
            status_code=403,
            content={"error": {"code": "BAD_ORIGIN", "message": "İzin verilmeyen kaynak."}},
        )
    return await call_next(request)


app.include_router(auth_router)
app.include_router(account_router)
app.include_router(orders_router)
app.include_router(market_router)
app.include_router(portfolio_router)
app.include_router(stream_router)
app.include_router(alerts_router)


_ready_log = logging.getLogger("app.ready")
DB_READY_TIMEOUT = 2.0


class ReadyOut(BaseModel):
    db: Literal["ok", "down"]
    market: Literal["HEALTHY", "DOWN"]
    symbols_open: int


async def _ping_db() -> None:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))


async def check_db_ready(timeout: float = DB_READY_TIMEOUT) -> bool:
    """Veritabanı bağlantısının çalıştığını SELECT 1 (varsayılan 2 sn sınırıyla) ile doğrular."""
    try:
        await asyncio.wait_for(_ping_db(), timeout=timeout)
        return True
    except Exception as exc:
        _ready_log.warning("/ready veritabanı kontrolü başarısız: %r", exc)
        return False


async def db_ready_dep() -> bool:
    """FastAPI Depends sarmalayıcısı; timeout dışarıya query param olarak açılmaz."""
    return await check_db_ready()


def get_ready_clock() -> Clock:
    return SystemClock()


@app.get("/health", tags=["system"])
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get(
    "/ready",
    tags=["system"],
    response_model=ReadyOut,
    responses={503: {"model": ReadyOut, "description": "Veritabanı erişilemez"}},
)
async def ready(
    response: Response,
    db_ok: Annotated[bool, Depends(db_ready_dep)],
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[QuoteStore, Depends(get_quote_store)],
    clock: Annotated[Clock, Depends(get_ready_clock)],
    quote_guard: Annotated[QuoteGuard, Depends(get_quote_guard)],
) -> ReadyOut:
    """Sistem hazırlık kontrolü: veritabanı + piyasa durumu. DB erişilemezse 503 döner."""
    guard = QuoteGuard(
        store=store,
        clock=clock,
        stale_seconds=settings.quote_stale_seconds,
        symbols=settings.symbol_list,
        provider=quote_guard.provider,
        source=settings.market_source,
    )
    symbols_open = sum(1 for sym in settings.symbol_list if guard.is_tradeable(sym))
    if not db_ok:
        response.status_code = 503
    return ReadyOut(
        db="ok" if db_ok else "down",
        market=guard.state,
        symbols_open=symbols_open,
    )


def _custom_openapi() -> dict[str, Any]:
    """Varsayılan 422 HTTPValidationError şemasını proje hata biçimine (ErrorBody) çevirir."""
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title,
        version=app.version,
        openapi_version=app.openapi_version,
        routes=app.routes,
    )
    schemas = schema.setdefault("components", {}).setdefault("schemas", {})
    schemas["ErrorBody"] = {
        "title": "ErrorBody",
        "type": "object",
        "properties": {
            "error": {
                "title": "Error",
                "type": "object",
                "properties": {
                    "code": {"title": "Code", "type": "string"},
                    "message": {"title": "Message", "type": "string"},
                },
                "required": ["code", "message"],
            }
        },
        "required": ["error"],
    }
    schemas.pop("HTTPValidationError", None)
    schemas.pop("ValidationError", None)
    for path_item in schema.get("paths", {}).values():
        for operation in path_item.values():
            if not isinstance(operation, dict):
                continue
            resp_422 = operation.get("responses", {}).get("422")
            if isinstance(resp_422, dict):
                resp_422["content"] = {
                    "application/json": {"schema": {"$ref": "#/components/schemas/ErrorBody"}}
                }
    app.openapi_schema = schema
    return app.openapi_schema


app.openapi = _custom_openapi
