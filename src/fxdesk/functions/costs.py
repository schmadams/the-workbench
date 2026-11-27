"""What holding and trading the US 500 daily-funded bet costs, for backtests.

  Spread     half the closing spread (from IG's own bars) on every change of size, in and out
  Funding    every calendar night a position is held: a long pays benchmark + markup on its notional (size x level),
             a short receives benchmark - markup (and pays if that's negative). Benchmark: SOFR, fed funds before
             April 2018. Weekend nights are charged too, counted as calendar days between sessions.
  Dividends  IG's US 500 is a price index; longs are credited the index's dividends and shorts debited, modelled as
             a constant yield per calendar day

The markup and dividend yield are assumptions, set below and fixed in advance: confirm IG's current funding markup
for index spread bets before trusting absolute numbers.
"""

from dataclasses import dataclass

import pandas as pd
from sqlalchemy import Engine

from fxdesk.functions.market_data import load_daily_bars

CALENDAR_DAYS_PER_YEAR = 365


@dataclass(frozen=True)
class CostAssumptions:
    funding_markup: float = 0.025  # a year, on top of the benchmark (IG's admin fee for index bets; to confirm)
    dividend_yield: float = 0.014  # a year: roughly the S&P 500's over 2016-2026
    fallback_spread_points: float = 0.8  # when a day has no stored spread


def benchmark_rates(engine: Engine, sessions: pd.DatetimeIndex) -> pd.Series:
    """The overnight benchmark as a decimal per year on each session: SOFR where it exists, fed funds before."""
    sofr = load_daily_bars(engine, "FRED:SOFR", "FRED")["close"]
    fed_funds = load_daily_bars(engine, "FRED:DFF", "FRED")["close"]
    combined = sofr.combine_first(fed_funds).sort_index()
    return (combined.reindex(combined.index.union(sessions)).ffill().reindex(sessions) / 100).rename("benchmark")


def carry(size: float, level: float, calendar_days: int, benchmark: float, assumptions: CostAssumptions) -> tuple[float, float]:
    """(funding, dividends) in £ for holding size £/pt (signed) at level for calendar_days; negative is a cost."""
    notional = abs(size) * level
    year_fraction = calendar_days / CALENDAR_DAYS_PER_YEAR
    if size > 0:
        funding = -notional * (benchmark + assumptions.funding_markup) * year_fraction
        dividends = notional * assumptions.dividend_yield * year_fraction
    elif size < 0:
        funding = notional * (benchmark - assumptions.funding_markup) * year_fraction
        dividends = -notional * assumptions.dividend_yield * year_fraction
    else:
        funding = dividends = 0.0
    return funding, dividends


def spread_cost(size_change: float, spread_points: float | None, assumptions: CostAssumptions) -> float:
    """£ paid (as a negative) to change size by size_change £/pt: half the spread on the traded amount."""
    spread = spread_points if spread_points is not None and spread_points == spread_points else assumptions.fallback_spread_points
    return -abs(size_change) * spread / 2
