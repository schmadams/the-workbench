"""Turns IG daily bars into one row per US trading day, ready for market_db.daily_bars.

IG labels each daily bar with its UK date. The US 500 reopens on Sunday at 23:00 UK, so IG sends a short Sunday bar;
that hour belongs to Monday's trading day, so it's folded into Monday: Monday's open becomes the Sunday open, the
high and low span both bars, and the close is Monday's. A stray Saturday bar would be folded forward the same way.
Prices are the mid of bid and ask; the closing bid and ask are kept for spread costs.
"""

from collections import defaultdict
from datetime import date, timedelta

from fxdesk.functions.models import PriceBar

SOURCE_IG = "IG"


def trading_date_for(bar_date: date) -> date:
    # Monday is weekday 0; Saturday 5 and Sunday 6 roll forward to Monday
    days_to_monday = {5: 2, 6: 1}.get(bar_date.weekday(), 0)
    return bar_date + timedelta(days=days_to_monday)


def mid(bid: float | None, ask: float | None) -> float | None:
    if bid is None or ask is None:
        return None
    return (bid + ask) / 2


def ig_daily_rows(epic: str, bars_with_raw_ids: list[tuple[PriceBar, int | None]]) -> list[dict]:
    """One row per trading day from any number of IG daily bars (several pulls may be combined; duplicates are dropped)."""
    unique_bars = {bar.time_local: (bar, raw_id) for bar, raw_id in bars_with_raw_ids}  # a later pull of the same bar wins
    bars_by_trading_date: dict[date, list[tuple[PriceBar, int | None]]] = defaultdict(list)
    for bar, raw_id in unique_bars.values():
        bars_by_trading_date[trading_date_for(bar.time_local.date())].append((bar, raw_id))

    rows = []
    for trading_date, day_bars in sorted(bars_by_trading_date.items()):
        day_bars.sort(key=lambda pair: pair[0].time_local)
        first_bar, last_bar, last_raw_id = day_bars[0][0], day_bars[-1][0], day_bars[-1][1]
        highs = [value for bar, _ in day_bars if (value := mid(bar.high_bid, bar.high_ask)) is not None]
        lows = [value for bar, _ in day_bars if (value := mid(bar.low_bid, bar.low_ask)) is not None]
        volumes = [bar.volume for bar, _ in day_bars if bar.volume is not None]
        rows.append(
            {
                "instrument": epic,
                "trading_date": trading_date,
                "source": SOURCE_IG,
                "open": mid(first_bar.open_bid, first_bar.open_ask),
                "high": max(highs) if highs else None,
                "low": min(lows) if lows else None,
                "close": mid(last_bar.close_bid, last_bar.close_ask),
                "close_bid": last_bar.close_bid,
                "close_ask": last_bar.close_ask,
                "volume": sum(volumes) if volumes else None,
                "bars_merged": len(day_bars),
                "raw_id": last_raw_id,
            }
        )
    return rows
