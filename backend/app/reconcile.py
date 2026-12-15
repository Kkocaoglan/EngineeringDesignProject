"""Mutabakat (K1 · Hafta 3 · görev 1.12 / #125).

Her hesap için altı değişmezi denetler:
  1. accounts.cash == SUM(cash_entries.amount)            (bakiye = nakit defterinin toplamı)
  2. positions.quantity == SUM(alım miktarı) − SUM(satım)  (pozisyon = işlemlerin toplamı)
  3. positions.cost_basis == Σ_BUY(notional+fee) − Σ_SELL(notional−fee) + Σ realized_pnl
  4. positions.quantity == 0 ise positions.cost_basis == 0
  5. Her işlem için trade_id ile bağlı tam bir nakit kaydı (kind = side, tutar uyumlu);
     INITIAL/DEPOSIT/WITHDRAW kaydında trade_id NULL, BUY/SELL kaydında dolu olmalı.
  6. Her FILLED emrin tam bir trade'i var; OPEN, CANCELLED ve REJECTED emirlerin hiç trade'i yok.
Tutarsızlık varsa listeler ve 1 koduyla çıkar; yoksa "0 tutarsızlık" yazar ve 0 ile çıkar.

Kullanım:  cd backend && python -m app.reconcile
Docker'da: docker compose exec backend python -m app.reconcile
(ops/restore.sh geri yüklemeden sonra bu komutu çalıştırır.)
"""

import asyncio
import sys
import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.money import fmt


@dataclass(frozen=True)
class Inconsistency:
    account_id: uuid.UUID
    kind: str  # "cash" | "position" | "cost" | "cost_zero" | "cash_entry" | "order_trade"
    symbol: str | None
    expected: Decimal  # defterden / işlemlerden hesaplanan
    actual: Decimal  # tabloda yazan
    detail: str | None = None  # nakit-işlem / emir-işlem eşleşmesinde id / sebep

    def __str__(self) -> str:
        if self.kind in ("cash", "position", "cost"):
            labels = {
                "cash": "nakit",
                "position": f"pozisyon {self.symbol}",
                "cost": f"maliyet {self.symbol}",
            }
            return (
                f"hesap {self.account_id} · {labels[self.kind]}: "
                f"tabloda {fmt(self.actual)}, hesaplanan {fmt(self.expected)} "
                f"(fark {fmt(self.actual - self.expected)})"
            )
        if self.kind == "cost_zero":
            return (
                f"hesap {self.account_id} · sıfır miktar maliyet {self.symbol}: "
                f"miktar 0 ama tabloda {fmt(self.actual)}, beklenen {fmt(self.expected)}"
            )
        if self.kind == "order_trade":
            sym = f" {self.symbol}" if self.symbol else ""
            extra = f" ({self.detail})" if self.detail else ""
            return (
                f"hesap {self.account_id} · emir-işlem{sym}{extra}: "
                f"tabloda {int(self.actual)} işlem, beklenen {int(self.expected)}"
            )
        sym = f" {self.symbol}" if self.symbol else ""
        extra = f" ({self.detail})" if self.detail else ""
        return (
            f"hesap {self.account_id} · nakit-işlem{sym}{extra}: "
            f"tabloda {fmt(self.actual)}, beklenen {fmt(self.expected)} "
            f"(fark {fmt(self.actual - self.expected)})"
        )


_CASH_SQL = text("""
    SELECT a.id, a.cash, COALESCE(SUM(ce.amount), 0) AS ledger
    FROM accounts a
    LEFT JOIN cash_entries ce ON ce.account_id = a.id
    GROUP BY a.id, a.cash
    HAVING a.cash <> COALESCE(SUM(ce.amount), 0)
""")

# Pozisyon tablosu ile işlem toplamı karşılaştırılır; iki taraftan birinde hiç satır olmayan
# (ör. işlemi olup pozisyonu silinmiş) durumlar da yakalansın diye FULL OUTER JOIN.
_POSITION_SQL = text("""
    WITH traded AS (
        SELECT account_id, symbol,
               SUM(CASE WHEN side = 'BUY' THEN quantity ELSE -quantity END) AS qty
        FROM trades
        GROUP BY account_id, symbol
    )
    SELECT COALESCE(p.account_id, t.account_id) AS account_id,
           COALESCE(p.symbol, t.symbol) AS symbol,
           COALESCE(t.qty, 0) AS expected,
           COALESCE(p.quantity, 0) AS actual
    FROM positions p
    FULL OUTER JOIN traded t ON t.account_id = p.account_id AND t.symbol = p.symbol
    WHERE COALESCE(p.quantity, 0) <> COALESCE(t.qty, 0)
""")

# Maliyet eşitliği: cost_basis == Σ_BUY(notional+fee) − Σ_SELL(notional−fee) + Σ realized_pnl.
# Pozisyon satırı tamamen kayıpsa ve net miktar != 0 ise _POSITION_SQL bunu zaten raporlar;
# aynı kayıp satır için mükerrer maliyet tutarsızlığı üretilmez.
_COST_SQL = text("""
    WITH traded AS (
        SELECT account_id, symbol,
               SUM(CASE WHEN side = 'BUY' THEN quantity ELSE -quantity END) AS qty,
               SUM(CASE WHEN side = 'BUY' THEN notional + fee ELSE -(notional - fee) END
                   + realized_pnl) AS cost
        FROM trades
        GROUP BY account_id, symbol
    )
    SELECT COALESCE(p.account_id, t.account_id) AS account_id,
           COALESCE(p.symbol, t.symbol) AS symbol,
           COALESCE(t.cost, 0) AS expected,
           COALESCE(p.cost_basis, 0) AS actual
    FROM positions p
    FULL OUTER JOIN traded t ON t.account_id = p.account_id AND t.symbol = p.symbol
    WHERE COALESCE(p.cost_basis, 0) <> COALESCE(t.cost, 0)
      AND (p.account_id IS NOT NULL OR COALESCE(t.qty, 0) = 0)
""")

_COST_ZERO_SQL = text("""
    SELECT account_id, symbol, cost_basis
    FROM positions
    WHERE quantity = 0 AND cost_basis <> 0
""")

# Her işlem için tam bir nakit kaydı, uyumlu tür/hesap ve tutar beklenir.
# FK gereği trade_id dolu bir INITIAL/DEPOSIT/WITHDRAW kaydı bad_meta ile yakalanır.
_TRADE_CASH_ENTRY_SQL = text("""
    SELECT t.account_id,
           t.symbol,
           t.id AS trade_id,
           CASE WHEN t.side = 'BUY' THEN -(t.notional + t.fee)
                ELSE t.notional - t.fee END AS expected,
           COALESCE(SUM(ce.amount), 0) AS actual,
           COUNT(ce.id) AS entry_count,
           COALESCE(BOOL_OR(ce.kind <> t.side OR ce.account_id <> t.account_id), FALSE) AS bad_meta
    FROM trades t
    LEFT JOIN cash_entries ce ON ce.trade_id = t.id
    GROUP BY t.id, t.account_id, t.symbol, t.side, t.notional, t.fee
    HAVING COUNT(ce.id) <> 1
        OR COALESCE(SUM(ce.amount), 0) <> CASE WHEN t.side = 'BUY'
                                               THEN -(t.notional + t.fee)
                                               ELSE t.notional - t.fee END
        OR COALESCE(BOOL_OR(ce.kind <> t.side OR ce.account_id <> t.account_id), FALSE)
""")

# trade_id NULL olabilen türler INITIAL, DEPOSIT ve WITHDRAW'dır; işlemsiz BUY/SELL yakalanır.
_ORPHAN_CASH_ENTRY_SQL = text("""
    SELECT id, account_id, kind, amount
    FROM cash_entries
    WHERE trade_id IS NULL AND kind NOT IN ('INITIAL', 'DEPOSIT', 'WITHDRAW')
""")

# DEPOSIT ve WITHDRAW kayıtlarında trade_id kesinlikle NULL olmalı.
_TRANSFER_TRADE_ID_SQL = text("""
    SELECT id, account_id, kind, amount, trade_id
    FROM cash_entries
    WHERE kind IN ('DEPOSIT', 'WITHDRAW') AND trade_id IS NOT NULL
""")

# FILLED emrin tam bir trade'i olmalı; OPEN, CANCELLED ve REJECTED emirlerin hiç trade'i olmamalı.
_ORDER_TRADE_SQL = text("""
    SELECT o.account_id,
           o.symbol,
           o.id AS order_id,
           o.status,
           CASE WHEN o.status = 'FILLED' THEN 1 ELSE 0 END AS expected,
           COUNT(t.id) AS actual
    FROM orders o
    LEFT JOIN trades t ON t.order_id = o.id
    GROUP BY o.id, o.account_id, o.symbol, o.status
    HAVING COUNT(t.id) <> CASE WHEN o.status = 'FILLED' THEN 1 ELSE 0 END
""")


def _cash_entry_detail(trade_id: uuid.UUID, entry_count: int, bad_meta: bool) -> str:
    parts = [f"işlem {trade_id}"]
    if entry_count != 1:
        parts.append(f"{entry_count} kayıt")
    if bad_meta:
        parts.append("tür/hesap uyumsuz")
    return ", ".join(parts)


async def reconcile(conn: AsyncConnection) -> list[Inconsistency]:
    issues = [Inconsistency(r.id, "cash", None, r.ledger, r.cash)
              for r in await conn.execute(_CASH_SQL)]
    issues += [Inconsistency(r.account_id, "position", r.symbol, r.expected, r.actual)
               for r in await conn.execute(_POSITION_SQL)]
    issues += [Inconsistency(r.account_id, "cost", r.symbol, r.expected, r.actual)
               for r in await conn.execute(_COST_SQL)]
    issues += [Inconsistency(r.account_id, "cost_zero", r.symbol, Decimal("0"), r.cost_basis)
               for r in await conn.execute(_COST_ZERO_SQL)]
    issues += [
        Inconsistency(
            r.account_id,
            "cash_entry",
            r.symbol,
            r.expected,
            r.actual,
            _cash_entry_detail(r.trade_id, r.entry_count, r.bad_meta),
        )
        for r in await conn.execute(_TRADE_CASH_ENTRY_SQL)
    ]
    issues += [
        Inconsistency(
            r.account_id,
            "cash_entry",
            None,
            Decimal("0"),
            r.amount,
            f"işlemsiz {r.kind} kaydı {r.id}",
        )
        for r in await conn.execute(_ORPHAN_CASH_ENTRY_SQL)
    ]
    issues += [
        Inconsistency(
            r.account_id,
            "cash_entry",
            None,
            Decimal("0"),
            r.amount,
            f"işleme bağlı {r.kind} kaydı {r.id} (işlem {r.trade_id})",
        )
        for r in await conn.execute(_TRANSFER_TRADE_ID_SQL)
    ]
    issues += [
        Inconsistency(
            r.account_id,
            "order_trade",
            r.symbol,
            Decimal(r.expected),
            Decimal(r.actual),
            f"emir {r.order_id} ({r.status})",
        )
        for r in await conn.execute(_ORDER_TRADE_SQL)
    ]
    return issues


async def _run() -> int:
    from app.db import engine  # komut satırından çalışınca bağlantı burada kurulur

    async with engine.connect() as conn:
        accounts = (await conn.execute(text("SELECT count(*) FROM accounts"))).scalar_one()
        issues = await reconcile(conn)
    await engine.dispose()
    for issue in issues:
        print(f"TUTARSIZ  {issue}")
    print(f"{accounts} hesap denetlendi · {len(issues)} tutarsızlık")
    return 1 if issues else 0


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # Türkçe Windows konsolunda da düzgün yazsın
    sys.exit(asyncio.run(_run()))


if __name__ == "__main__":
    main()
