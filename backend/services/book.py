"""The Book: account, open positions, realised PnL over time and trade history, read from IG.

Realised PnL counts every transaction except deposits and withdrawals: closed deals, plus funding, dividend adjustments
and charges, which IG books as their own lines. Once the ledger exists (phase 5) these numbers come from it instead,
reconciled against IG.
"""

from datetime import timedelta

from fxdesk.functions import market_db
from fxdesk.functions.models import Transaction

from backend import ig

HISTORY_DAYS = 365


def account() -> dict:
    def fetch(client):
        accounts = client.get_accounts()
        active = next(item for item in accounts if item["accountId"] == client.current_account_id)
        return {"account_id": active["accountId"], "name": active["accountName"], "currency": active.get("currency", "GBP"), "environment": client.settings.ig_environment, **active["balance"]}

    return ig.cached("account", fetch)


def positions() -> list[dict]:
    def fetch(client):
        return [
            {
                "deal_id": position.deal_id,
                "market": position.instrument_name,
                "epic": position.epic,
                "direction": position.direction,
                "size": position.size,
                "open_level": position.open_level,
                "current_level": position.close_level,
                "stop_level": position.stop_level,
                "limit_level": position.limit_level,
                "pnl": position.unrealised_pnl,
                "opened_utc": position.created_utc.isoformat() if position.created_utc else None,
                "market_status": position.market_status,
            }
            for position in client.get_positions()
        ]

    return ig.cached("positions", fetch)


def transactions(days: int = HISTORY_DAYS) -> list[Transaction]:
    start = market_db.utc_now() - timedelta(days=days)
    return ig.cached(f"transactions-{days}", lambda client: client.get_transactions(start))


def trade_history(days: int = HISTORY_DAYS) -> list[dict]:
    return [
        {
            "time_utc": item.time_utc.isoformat(),
            "type": item.transaction_type,
            "market": item.instrument_name,
            "size": item.size,
            "open_level": item.open_level,
            "close_level": item.close_level,
            "amount": item.amount,
            "is_cash": item.is_cash,
            "reference": item.reference,
        }
        for item in transactions(days)
    ]


def pnl_series(days: int = HISTORY_DAYS) -> dict:
    """Cumulative realised PnL by day, and the split between trading and costs (funding, charges)."""
    by_day: dict[str, float] = {}
    trading = costs = 0.0
    for item in sorted(transactions(days), key=lambda transaction: transaction.time_utc):
        if item.is_cash:
            continue
        day = item.time_utc.date().isoformat()
        by_day[day] = by_day.get(day, 0.0) + item.amount
        if item.transaction_type == "DEAL":
            trading += item.amount
        else:
            costs += item.amount
    cumulative, running = [], 0.0
    for day, amount in by_day.items():
        running += amount
        cumulative.append({"date": day, "pnl": amount, "cumulative": running})
    return {"days": cumulative, "realised_total": running, "trading": trading, "costs": costs}
