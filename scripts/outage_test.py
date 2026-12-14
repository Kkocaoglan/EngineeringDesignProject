"""Kapı 3 kesinti testi (K3 · görev 3.12).

Gerçek Docker ortamında:
1. `db` ve `backend` servislerini geçici `--internal` (internetsiz) bir Docker ağına bağlar,
   böylece varsayılan ağ (`*_default`) kesildiğinde backend Binance/internet erişimini kaybeder
   ama PostgreSQL ile konuşmaya ve HTTP isteklerini yanıtlamaya devam eder.
2. Kesinti öncesi emrin 201 ile geçtiğini doğrular.
3. `docker network disconnect` ile backend'in dış ağını keser; emirlerin `409 QUOTE_STALE` ile
   kapanma süresini ve SSE `market_status` durumunun `DOWN` oluşunu ölçer.
4. `docker network connect` ile ağı geri verir; Binance WebSocket'in otomatik yeniden bağlanıp
   emirlerin tekrar `201` ile açılma süresini ölçer.

Kullanım (proje kök dizininden, `docker compose up -d --build db backend` çalışırken):
    python scripts/outage_test.py
"""

import json
import subprocess
import sys
import time
from datetime import UTC, datetime

INTERNAL_NET = "edp_outage_internal_tmp"


def _run(cmd: list[str], check: bool = True) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", check=False)
    if check and proc.returncode != 0:
        raise RuntimeError(f"Komut başarısız ({' '.join(cmd)}): {proc.stderr.strip()}")
    return proc.stdout.strip()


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


def _setup_user_cookie() -> str:
    code = """
import json, uuid, httpx
email = f"outage-{uuid.uuid4().hex[:8]}@example.com"
pw = "guclu-sifre-123"
with httpx.Client(base_url="http://127.0.0.1:8000", timeout=5.0) as c:
    r_reg = c.post("/auth/register", json={"email": email, "password": pw})
    assert r_reg.status_code == 201, r_reg.text
    r_log = c.post("/auth/login", json={"email": email, "password": pw})
    assert r_log.status_code == 200, r_log.text
    print(json.dumps({"email": email, "session": r_log.cookies.get("session")}))
"""
    return _probe_in_backend(code)["session"]


def _try_order_and_markets(session_cookie: str) -> dict:
    code = f"""
import json, uuid, httpx
with httpx.Client(
    base_url="http://127.0.0.1:8000",
    cookies={{"session": {session_cookie!r}}},
    timeout=5.0,
) as c:
    m = c.get("/markets").json()
    btc = next((x for x in m if x["symbol"] == "BTCUSDT"), None)
    r = c.post(
        "/orders",
        headers={{"Idempotency-Key": str(uuid.uuid4())}},
        json={{"symbol": "BTCUSDT", "side": "BUY", "quantity": "0.001"}},
    )
    body = r.json()
    err_code = body.get("error", {{}}).get("code") if isinstance(body, dict) else None
    print(json.dumps({{
        "order_status": r.status_code,
        "error_code": err_code,
        "btc_tradeable": btc["tradeable"] if btc else None,
        "tradeable_count": sum(1 for x in m if x.get("tradeable")),
    }}))
"""
    return _probe_in_backend(code)


def _read_first_sse_status() -> dict:
    code = """
import json, httpx
with httpx.Client(base_url="http://127.0.0.1:8000", timeout=5.0) as c:
    with c.stream("GET", "/stream") as resp:
        for line in resp.iter_lines():
            if line.startswith("data: "):
                print(line[6:])
                break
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
    _run(["docker", "network", "create", "--internal", INTERNAL_NET])
    be_disconnected = False
    db_disconnected = False
    try:
        _run(["docker", "network", "connect", "--alias", "db", INTERNAL_NET, db_cid])
        _run(["docker", "network", "connect", INTERNAL_NET, be_cid])
        _run(["docker", "network", "disconnect", default_net, db_cid])
        db_disconnected = True
        _run(["docker", "compose", "restart", "backend"])
        # Backend açılışını bekle (/health 200)
        for _ in range(30):
            try:
                health = _probe_in_backend(
                    "import json, httpx; "
                    'print(json.dumps(httpx.get("http://127.0.0.1:8000/health", timeout=2).json()))'
                )
                if health.get("status") == "ok":
                    break
            except Exception:
                time.sleep(0.5)

        session = _setup_user_cookie()

        # 1) Kesinti öncesi sağlıklı durum bekle
        pre_status = _read_first_sse_status()
        for _ in range(20):
            res_before = _try_order_and_markets(session)
            if res_before["order_status"] == 201:
                break
            time.sleep(0.5)
        assert res_before["order_status"] == 201, f"Kesinti öncesi emir başarısız: {res_before}"
        pre_status = _read_first_sse_status()
        print(f"1) Kesinti öncesi: emir={res_before['order_status']}, market_status={pre_status}")

        # 2) Ağ kesintisi: docker network disconnect
        t_disconnect = time.monotonic()
        _run(["docker", "network", "disconnect", default_net, be_cid])
        be_disconnected = True
        print("2) docker network disconnect uygulandı, emirlerin kapanması bekleniyor...")

        close_elapsed: float | None = None
        res_closed: dict = {}
        while time.monotonic() - t_disconnect < 30.0:
            res_closed = _try_order_and_markets(session)
            if res_closed["order_status"] == 409 and res_closed["error_code"] == "QUOTE_STALE":
                close_elapsed = time.monotonic() - t_disconnect
                break
            time.sleep(0.5)
        assert close_elapsed is not None, f"Emirler 30 sn içinde kapanmadı: {res_closed}"
        down_status = _read_first_sse_status()
        print(
            f"   Emirler kapandı: {close_elapsed:.2f} sn | "
            f"emir={res_closed['order_status']} ({res_closed['error_code']}) | "
            f"market_status={down_status}"
        )

        # 3) Bağlantıyı geri ver: docker network connect
        t_reconnect = time.monotonic()
        _run(["docker", "network", "connect", default_net, be_cid])
        be_disconnected = False
        print("3) docker network connect uygulandı, emirlerin tekrar açılması bekleniyor...")

        reopen_elapsed: float | None = None
        res_reopened: dict = {}
        while time.monotonic() - t_reconnect < 60.0:
            res_reopened = _try_order_and_markets(session)
            if res_reopened["order_status"] == 201:
                reopen_elapsed = time.monotonic() - t_reconnect
                break
            time.sleep(0.5)
        assert reopen_elapsed is not None, f"Emirler 60 sn içinde açılmadı: {res_reopened}"
        up_status = _read_first_sse_status()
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
            _run(["docker", "network", "connect", default_net, be_cid], check=False)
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
