"""Demo hesabı ve örnek işlemler (K1 · Issue #85).

Çalışan backend'in HTTP API'si üzerinden demo kullanıcısını hazırlar ve dört örnek
emir gönderir. Doğrudan SQL yazmaz, fiyat uydurmaz; aynı anahtarlarla tekrar
çalıştırıldığında yeni işlem açmadan mevcut sonuçları doğrular.

Kullanım:  cd backend && python -m app.seed_demo
Docker'da: docker compose exec backend python -m app.seed_demo
"""

import asyncio
import os
import sys
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

DEFAULT_API_URL = "http://localhost:8000"
DEFAULT_EMAIL = "demo@example.com"
DEFAULT_PASSWORD = "DemoSifre2026"

DEMO_ORDERS: tuple[tuple[str, str, str], ...] = (
    ("BUY", "BTCUSDT", "0.02"),
    ("BUY", "ETHUSDT", "0.5"),
    ("BUY", "SOLUSDT", "5"),
    ("SELL", "BTCUSDT", "0.01"),
)

RETRY_DELAY_SECONDS = 2.0
MAX_ORDER_ATTEMPTS = 5
MAX_RATE_LIMIT_RETRIES = 5

SleepFn = Callable[[float], Awaitable[Any]]


class SeedError(RuntimeError):
    """Demo verisi hazırlanırken HTTP/iş kuralı hatası oluştuğunda fırlatılır."""


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def _idempotency_key(email: str, step: int) -> str:
    normalized = _normalize_email(email)
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"seed-demo:{normalized}:{step}"))


def _error_info(resp: httpx.Response) -> tuple[str, str]:
    try:
        data = resp.json()
    except ValueError:
        return "", resp.text.strip()
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            return str(err.get("code") or ""), str(err.get("message") or "")
        detail = data.get("detail")
        if detail is not None:
            return "", str(detail)
    return "", resp.text.strip()


def _format_http_error(context: str, resp: httpx.Response) -> str:
    code, message = _error_info(resp)
    if code and message:
        return f"{context} (HTTP {resp.status_code} · {code}): {message}"
    if code:
        return f"{context} (HTTP {resp.status_code} · {code})"
    if message:
        return f"{context} (HTTP {resp.status_code}): {message}"
    return f"{context} (HTTP {resp.status_code})"


def _retry_after(resp: httpx.Response, default: float = 1.0) -> float:
    raw = resp.headers.get("Retry-After")
    if raw is None:
        return default
    try:
        return max(float(raw), 0.0)
    except ValueError:
        return default


async def _post_auth(
    client: httpx.AsyncClient,
    path: str,
    payload: dict[str, str],
    sleep: SleepFn,
) -> httpx.Response:
    rate_limit_attempts = 0
    while True:
        resp = await client.post(path, json=payload)
        if resp.status_code != 429:
            return resp
        rate_limit_attempts += 1
        if rate_limit_attempts > MAX_RATE_LIMIT_RETRIES:
            raise SeedError(f"{path} isteği hız sınırına takıldı (429).")
        await sleep(_retry_after(resp))


def _keep_session(client: httpx.AsyncClient, resp: httpx.Response) -> None:
    """Oturum çerezini istemciye elle yazar.

    Canlıda COOKIE_SECURE=true iken çerez `Secure` işaretlidir; betik backend'e konteyner içinden
    http:// ile bağlandığında httpx bu çerezi sonraki isteklerde göndermez ve emirler 401 alır.
    """
    value = resp.cookies.get("session")
    if value:
        client.cookies.set("session", value)


async def _ensure_logged_in(
    client: httpx.AsyncClient,
    email: str,
    password: str,
    sleep: SleepFn,
) -> None:
    email = _normalize_email(email)
    creds = {"email": email, "password": password}
    login_resp = await _post_auth(client, "/auth/login", creds, sleep)
    if login_resp.status_code == 200:
        _keep_session(client, login_resp)
        return
    if login_resp.status_code != 401:
        raise SeedError(_format_http_error("Giriş başarısız", login_resp))

    reg_resp = await _post_auth(client, "/auth/register", creds, sleep)
    if reg_resp.status_code != 201:
        code, _ = _error_info(reg_resp)
        if reg_resp.status_code == 409 and code == "EMAIL_TAKEN":
            raise SeedError(
                f"{email} zaten kayıtlı ancak DEMO_PASSWORD eşleşmedi (401/409)."
            )
        raise SeedError(_format_http_error("Demo hesabı kaydı başarısız", reg_resp))

    login_resp = await _post_auth(client, "/auth/login", creds, sleep)
    if login_resp.status_code != 200:
        raise SeedError(_format_http_error("Kayıt sonrası giriş başarısız", login_resp))
    _keep_session(client, login_resp)


async def _place_order(
    client: httpx.AsyncClient,
    email: str,
    step: int,
    side: str,
    symbol: str,
    quantity: str,
    sleep: SleepFn,
) -> dict[str, Any]:
    idem_key = _idempotency_key(email, step)
    # expected_price gönderilmez: emir gövdesi sabit kalsın ki fiyat değişse de
    # aynı Idempotency-Key ile tekrar çalıştırma 422 IDEMPOTENCY_KEY_REUSED almasın.
    payload = {"symbol": symbol, "side": side, "quantity": quantity}
    conflict_attempts = 0
    rate_limit_attempts = 0

    while True:
        resp = await client.post(
            "/orders",
            json=payload,
            headers={"Idempotency-Key": idem_key},
        )
        if resp.status_code in (200, 201):
            return resp.json()

        if resp.status_code == 429:
            rate_limit_attempts += 1
            if rate_limit_attempts > MAX_RATE_LIMIT_RETRIES:
                raise SeedError(
                    f"Emir {step} ({side} {symbol} {quantity}) hız sınırına takıldı (429)."
                )
            await sleep(_retry_after(resp))
            continue

        code, message = _error_info(resp)
        if resp.status_code == 409 and code == "QUOTE_STALE":
            conflict_attempts += 1
            if conflict_attempts < MAX_ORDER_ATTEMPTS:
                await sleep(RETRY_DELAY_SECONDS)
                continue
            detail = f"{code}: {message}" if message else code
            raise SeedError(
                f"Emir {step} ({side} {symbol} {quantity}) {MAX_ORDER_ATTEMPTS} denemede "
                f"gerçekleşmedi ({detail})."
            )

        raise SeedError(_format_http_error(f"Emir {step} ({side} {symbol} {quantity})", resp))


async def _count_trades(client: httpx.AsyncClient) -> int:
    total = 0
    cursor: str | None = None
    while True:
        params: dict[str, Any] = {"limit": 100}
        if cursor is not None:
            params["cursor"] = cursor
        resp = await client.get("/trades", params=params)
        if resp.status_code != 200:
            raise SeedError(_format_http_error("İşlemler okunamadı", resp))
        data = resp.json()
        total += len(data.get("items", []))
        cursor = data.get("next_cursor")
        if not cursor:
            return total


async def seed(
    client: httpx.AsyncClient,
    email: str = DEFAULT_EMAIL,
    password: str = DEFAULT_PASSWORD,
    sleep: SleepFn = asyncio.sleep,
) -> dict[str, Any]:
    """Demo hesabını oluşturur/giriş yapar, örnek emirleri gönderir ve özeti döner."""
    normalized_email = _normalize_email(email)
    await _ensure_logged_in(client, normalized_email, password, sleep)

    orders: list[dict[str, Any]] = []
    for step, (side, symbol, quantity) in enumerate(DEMO_ORDERS, start=1):
        order = await _place_order(client, normalized_email, step, side, symbol, quantity, sleep)
        orders.append(order)

    portfolio_resp = await client.get("/portfolio")
    if portfolio_resp.status_code != 200:
        raise SeedError(_format_http_error("Portföy okunamadı", portfolio_resp))
    portfolio = portfolio_resp.json()
    trade_count = await _count_trades(client)

    return {
        "email": normalized_email,
        "cash": portfolio["cash"],
        "positions": portfolio["positions"],
        "trade_count": trade_count,
        "orders": orders,
    }


def _print_summary(summary: dict[str, Any], *, using_default_password: bool = True) -> None:
    password_line = (
        DEFAULT_PASSWORD if using_default_password else "(DEMO_PASSWORD ile verildi)"
    )
    print(f"E-posta: {summary['email']}")
    print(f"Şifre:   {password_line}")
    print(f"Nakit:   {summary['cash']} USDT")
    positions = summary["positions"]
    if positions:
        print("Pozisyonlar:")
        for pos in positions:
            avg = pos.get("avg_cost")
            suffix = f" (ort. {avg})" if avg is not None else ""
            print(f"  - {pos['symbol']}: {pos['quantity']}{suffix}")
    else:
        print("Pozisyonlar: (yok)")
    print(f"İşlem sayısı: {summary['trade_count']}")


async def _run() -> int:
    api_url = (os.environ.get("SEED_API_URL") or "").strip().rstrip("/") or DEFAULT_API_URL
    email = (os.environ.get("DEMO_EMAIL") or "").strip() or DEFAULT_EMAIL
    password = os.environ.get("DEMO_PASSWORD") or DEFAULT_PASSWORD

    try:
        async with httpx.AsyncClient(base_url=api_url, timeout=15.0) as client:
            summary = await seed(client, email, password)
    except httpx.RequestError:
        print(f"Hata: backend çalışıyor mu? ({api_url})", file=sys.stderr)
        return 1
    except SeedError as exc:
        print(f"Hata: {exc}", file=sys.stderr)
        return 1

    _print_summary(summary, using_default_password=password == DEFAULT_PASSWORD)
    return 0


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # Türkçe Windows konsolunda da düzgün yazsın
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(asyncio.run(_run()))


if __name__ == "__main__":
    main()
