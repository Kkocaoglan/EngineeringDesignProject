"""Kapı 3 kesinti testi (K3 · görev 3.12).

Gerçek Docker ortamında:
1. `db` ve `backend` servislerini geçici `--internal` (internetsiz) bir Docker ağına bağlar,
   böylece varsayılan ağ (`*_default`) kesildiğinde backend Binance/internet erişimini kaybeder
   ama PostgreSQL ile konuşmaya ve HTTP isteklerini yanıtlamaya devam eder.
2. Kesinti öncesi emrin 201 ile geçtiğini ve SSE `market_status.state == "HEALTHY"` olduğunu
   doğrular.
3. `docker network disconnect` ile backend'in dış ağını keser; emirlerin `409 QUOTE_STALE` ile
   kapanma süresini, `trades` satır sayısının değişmediğini ve SSE `market_status.state == "DOWN"`
   oluşunu ölçer ve doğrular.
4. `docker network connect --alias backend` ile ağı geri verir; Binance WebSocket'in otomatik
   yeniden bağlanıp emirlerin tekrar `201` ile açılma süresini ve `HEALTHY` durumunu doğrular.

Kullanım (proje kök dizininden, `docker compose up -d --build db backend` çalışırken):
    python scripts/outage_test.py
"""

import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

INTERNAL_NET = "edp_outage_internal_tmp"
ROOT_DIR = Path(__file__).resolve().parent.parent


def _read_env_setting(key: str, default: str) -> str:
    env_val = os.environ.get(key, "").strip()
    if env_val:
        return env_val
    env_file = ROOT_DIR / ".env"
    if env_file.is_file():
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            if k.strip() == key:
                val = v.strip().strip('"').strip("'")
                if val:
                    return val
    return default


def _run(cmd: list[str], check: bool = True) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", check=False)
    if check and proc.returncode != 0:
        raise RuntimeError(f"Komut başarısız ({' '.join(cmd)}): {proc.stderr.strip()}")
    return proc.stdout.strip()


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def _container_id(service: str) -> str:
    cid = _run(["docker", "compose", "ps", "-q", service])
    if not cid:
        raise RuntimeError(f"'{service}' konteyneri çalışmıyor. Önce `docker compose up -d` açın.")
    return cid.splitlines()[0].strip()


def _default_network(container_id: str) -> str:
    raw = _run(
        [
            "docker",
            "inspect",
            container_id,
            "--format",
            "{{range $k, $v := .NetworkSettings.Networks}}{{$k}}\n{{end}}",
        ]
    )
    nets = [n.strip() for n in raw.splitlines() if n.strip() and n.strip() != INTERNAL_NET]
    if not nets:
        raise RuntimeError("Konteynerin bağlı olduğu varsayılan Docker ağı bulunamadı.")
    return nets[0]


def _probe_in_backend(code: str) -> dict:
    out = _run(["docker", "compose", "exec", "-T", "backend", "python", "-c", code])
    return json.loads(out)


def _count_trades() -> int:
    pg_user = _read_env_setting("POSTGRES_USER", "app")
    pg_db = _read_env_setting("POSTGRES_DB", "portfolio")
    out = _run(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "db",
            "psql",
            "-U",
            pg_user,
            "-d",
            pg_db,
            "-tA",
            "-c",
            "SELECT count(*) FROM trades;",
        ]
    )
    return int(out.strip())


def _setup_user_cookie() -> str:
    code = """
import json, uuid, httpx
email = f"outage-{uuid.uuid4().hex[:8]}@example.com"
pw = "guclu-sifre-123"
with httpx.Client(base_url="http://127.0.0.1:8000", timeout=5.0) as c:
    r_reg = c.post("/auth/register", json={"email": email, "password": pw})
    if r_reg.status_code != 201:
        raise SystemExit(f"register failed: {r_reg.status_code} {r_reg.text}")
    r_log = c.post("/auth/login", json={"email": email, "password": pw})
    if r_log.status_code != 200:
        raise SystemExit(f"login failed: {r_log.status_code} {r_log.text}")
    print(json.dumps({"email": email, "session": r_log.cookies.get("session")}))
"""
    return _probe_in_backend(code)["session"]


def _try_order_and_markets(session_cookie: str) -> dict:
    code = f"""
import json, uuid, httpx
try:
    with httpx.Client(
        base_url="http://127.0.0.1:8000",
        cookies={{"session": {session_cookie!r}}},
        timeout=5.0,
    ) as c:
        m_resp = c.get("/markets")
        m = m_resp.json() if m_resp.status_code == 200 else []
        btc = next((x for x in m if x.get("symbol") == "BTCUSDT"), None)
        r = c.post(
            "/orders",
            headers={{"Idempotency-Key": str(uuid.uuid4())}},
            json={{"symbol": "BTCUSDT", "side": "BUY", "quantity": "0.001"}},
        )
        try:
            body = r.json()
        except ValueError:
            body = None
        err_code = body.get("error", {{}}).get("code") if isinstance(body, dict) else None
        print(json.dumps({{
            "order_status": r.status_code,
            "error_code": err_code,
            "btc_tradeable": btc["tradeable"] if btc else None,
            "tradeable_count": sum(1 for x in m if x.get("tradeable")),
        }}))
except httpx.HTTPError as exc:
    print(json.dumps({{"order_status": None, "error_code": f"HTTP_ERROR: {{exc!r}}"}}))
"""
    return _probe_in_backend(code)


def _read_first_sse_status() -> dict:
    code = """
import json, httpx
with httpx.Client(base_url="http://127.0.0.1:8000", timeout=5.0) as c:
    with c.stream("GET", "/stream") as resp:
        current_event = None
        for line in resp.iter_lines():
            if line.startswith("event: "):
                current_event = line[7:].strip()
            elif line.startswith("data: ") and current_event == "market_status":
                print(line[6:])
                break
        else:
            raise SystemExit("SSE market_status olayı okunamadı")
"""
    return _probe_in_backend(code)


def main() -> int:
    db_cid = _container_id("db")
    be_cid = _container_id("backend")
    default_net = _default_network(be_cid)
    started_at = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    print(f"[{started_at}] Varsayılan ağ: {default_net}")

    # Geçici internetsiz iç ağ oluştur: db yalnızca iç ağda, backend ise iç ağ + dış ağda olsun.
    # Böylece `docker network disconnect <default_net> <backend>` yalnızca Binance/internet
    # erişimini keser; backend <-> PostgreSQL bağlantısı kesintisiz kalır.
    _run(["docker", "network", "rm", INTERNAL_NET], check=False)
    be_disconnected = False
    db_disconnected = False
    try:
        _run(["docker", "network", "create", "--internal", INTERNAL_NET])
        _run(["docker", "network", "connect", "--alias", "db", INTERNAL_NET, db_cid])
        _run(["docker", "network", "connect", "--alias", "backend", INTERNAL_NET, be_cid])
        db_disconnected = True
        _run(["docker", "network", "disconnect", default_net, db_cid])
        _run(["docker", "compose", "restart", "backend"])

        # Backend açılışını bekle (/health 200)
        healthy = False
        for _ in range(30):
            try:
                health = _probe_in_backend(
                    "import json, httpx; "
                    'print(json.dumps(httpx.get("http://127.0.0.1:8000/health", timeout=2).json()))'
                )
                if health.get("status") == "ok":
                    healthy = True
                    break
            except Exception:
                time.sleep(0.5)
        _require(healthy, "Backend 15 sn içinde /health 200 dönmedi.")

        session = _setup_user_cookie()

        # 1) Kesinti öncesi sağlıklı durum bekle
        res_before: dict = {}
        for _ in range(20):
            res_before = _try_order_and_markets(session)
            if res_before.get("order_status") == 201:
                break
            time.sleep(0.5)
        _require(
            res_before.get("order_status") == 201,
            f"Kesinti öncesi emir başarısız: {res_before}",
        )
        pre_status = _read_first_sse_status()
        _require(
            pre_status.get("state") == "HEALTHY" and pre_status.get("source") == "live",
            f"Kesinti öncesi market_status HEALTHY/live değil (.env MARKET_SOURCE=live olmalı): "
            f"{pre_status}",
        )
        print(f"1) Kesinti öncesi: emir={res_before['order_status']}, market_status={pre_status}")

        # 2) Ağ kesintisi: docker network disconnect
        t_disconnect = time.monotonic()
        be_disconnected = True
        _run(["docker", "network", "disconnect", default_net, be_cid])
        print("2) docker network disconnect uygulandı, emirlerin kapanması bekleniyor...")

        close_elapsed: float | None = None
        res_closed: dict = {}
        trades_before_reject = _count_trades()
        while time.monotonic() - t_disconnect < 30.0:
            trades_before_reject = _count_trades()
            res_closed = _try_order_and_markets(session)
            if (
                res_closed.get("order_status") == 409
                and res_closed.get("error_code") == "QUOTE_STALE"
            ):
                close_elapsed = time.monotonic() - t_disconnect
                break
            time.sleep(0.5)
        _require(close_elapsed is not None, f"Emirler 30 sn içinde kapanmadı: {res_closed}")
        trades_after_reject = _count_trades()
        _require(
            trades_after_reject == trades_before_reject,
            f"Reddedilen emirde trades değişti: {trades_before_reject} -> {trades_after_reject}",
        )
        down_status = _read_first_sse_status()
        _require(
            down_status.get("state") == "DOWN",
            f"Kesinti sırasında market_status DOWN değil: {down_status}",
        )
        print(
            f"   Emirler kapandı: {close_elapsed:.2f} sn | "
            f"emir={res_closed['order_status']} ({res_closed['error_code']}) | "
            f"trades değişmedi ({trades_after_reject}) | market_status={down_status}"
        )

        # 3) Bağlantıyı geri ver: docker network connect (--alias backend korunur)
        t_reconnect = time.monotonic()
        _run(["docker", "network", "connect", "--alias", "backend", default_net, be_cid])
        be_disconnected = False
        print("3) docker network connect uygulandı, emirlerin tekrar açılması bekleniyor...")

        reopen_elapsed: float | None = None
        res_reopened: dict = {}
        while time.monotonic() - t_reconnect < 60.0:
            res_reopened = _try_order_and_markets(session)
            if res_reopened.get("order_status") == 201:
                reopen_elapsed = time.monotonic() - t_reconnect
                break
            time.sleep(0.5)
        _require(reopen_elapsed is not None, f"Emirler 60 sn içinde açılmadı: {res_reopened}")
        up_status = _read_first_sse_status()
        _require(
            up_status.get("state") == "HEALTHY",
            f"Toparlanma sonrası market_status HEALTHY değil: {up_status}",
        )
        print(
            f"   Emirler tekrar açıldı: {reopen_elapsed:.2f} sn | "
            f"emir={res_reopened['order_status']} | market_status={up_status}"
        )

        summary = {
            "measured_at_utc": started_at,
            "network": default_net,
            "before_order_status": res_before["order_status"],
            "before_market_status": pre_status,
            "close_seconds": round(close_elapsed, 2),
            "during_order_status": res_closed["order_status"],
            "during_error_code": res_closed["error_code"],
            "trades_unchanged_on_reject": trades_after_reject == trades_before_reject,
            "down_market_status": down_status,
            "reopen_seconds": round(reopen_elapsed, 2),
            "after_order_status": res_reopened["order_status"],
            "recovered_market_status": up_status,
        }
        print("\n=== ÖZET JSON ===")
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return 0
    finally:
        if be_disconnected:
            _run(
                ["docker", "network", "connect", "--alias", "backend", default_net, be_cid],
                check=False,
            )
        if db_disconnected:
            _run(
                ["docker", "network", "connect", "--alias", "db", default_net, db_cid],
                check=False,
            )
        _run(["docker", "network", "disconnect", INTERNAL_NET, be_cid], check=False)
        _run(["docker", "network", "disconnect", INTERNAL_NET, db_cid], check=False)
        _run(["docker", "network", "rm", INTERNAL_NET], check=False)
        _run(["docker", "compose", "restart", "db", "backend"], check=False)


if __name__ == "__main__":
    sys.exit(main())
