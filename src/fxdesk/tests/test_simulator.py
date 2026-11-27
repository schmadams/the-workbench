import math
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from fxdesk.functions import signals
from fxdesk.functions.costs import CostAssumptions, carry, spread_cost
from fxdesk.functions.simulator import BookRules, round_size, simulate, summarise, target_size

NO_COSTS = CostAssumptions(funding_markup=0.0, dividend_yield=0.0, fallback_spread_points=0.0)
RULES = BookRules()


def bars_from_closes(closes, opens=None, highs=None, lows=None, spread=0.0, start="2026-01-05"):
    index = pd.bdate_range(start, periods=len(closes))
    closes = np.asarray(closes, dtype=float)
    opens = closes if opens is None else np.asarray(opens, dtype=float)
    highs = np.maximum(opens, closes) if highs is None else np.asarray(highs, dtype=float)
    lows = np.minimum(opens, closes) if lows is None else np.asarray(lows, dtype=float)
    return pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": closes, "spread": spread}, index=index)


def constant(bars, value):
    return pd.Series(value, index=bars.index, dtype=float)


def test_size_grid():
    assert round_size(0.057, RULES) == 0.05
    assert round_size(0.031, RULES) == 0.04  # at least half the minimum: rounds up to it
    assert round_size(0.019, RULES) == 0.0  # less than half: no position
    assert round_size(-0.12, RULES) == -0.12


def test_vol_targeting_on_a_small_book():
    # £500 at 15% target vol, index at 7,000 with 20% annual vol: raw £0.054/pt -> 0.05
    daily_variance = 0.20**2 / 252
    assert target_size(1.0, 500.0, 7000.0, daily_variance, RULES) == 0.05
    # at 60% vol the raw size (0.018) is under half the minimum: stand aside
    assert target_size(1.0, 500.0, 7000.0, 0.60**2 / 252, RULES) == 0.0
    assert target_size(1.0, 500.0, 7000.0, daily_variance, replace(RULES, fixed_size=0.04)) == 0.04


def test_carry_long_and_short():
    costs = CostAssumptions(funding_markup=0.025, dividend_yield=0.014)
    funding, dividends = carry(0.04, 7300.0, 3, 0.04, costs)  # a weekend: three nights
    notional = 0.04 * 7300
    assert funding == pytest.approx(-notional * 0.065 * 3 / 365)
    assert dividends == pytest.approx(notional * 0.014 * 3 / 365)
    short_funding, short_dividends = carry(-0.04, 7300.0, 1, 0.04, costs)
    assert short_funding == pytest.approx(notional * 0.015 / 365)  # a short receives benchmark - markup
    assert short_dividends < 0
    assert spread_cost(0.08, 0.7, costs) == pytest.approx(-0.028)


def test_a_signal_earns_only_the_moves_after_it():
    bars = bars_from_closes([7000, 7100, 7100, 7050])
    signal = pd.Series([0.0, 1.0, 1.0, 1.0], index=bars.index)  # turns long at the close of the +100 day
    rules = replace(RULES, fixed_size=0.04, costs=NO_COSTS)
    result = simulate(bars, signal, constant(bars, 0.01**2), constant(bars, 0.0), rules)
    assert result["price_pnl"].tolist() == pytest.approx([0.0, 0.0, 0.0, -50 * 0.04])  # never the day it decided on
    assert result["equity"].iloc[-1] == pytest.approx(500 - 2.0)


def test_stop_fills_at_the_stop_or_at_a_gap_open():
    variance = constant(bars_from_closes([0] * 3), 0.01**2)  # 1% daily sd: a 2-sd stop is 140 pts below 7,000
    rules = replace(RULES, fixed_size=0.04, costs=NO_COSTS)

    touched = bars_from_closes([7000, 6950, 6950], lows=[7000, 6800, 6950])
    result = simulate(touched, constant(touched, 1.0), variance.set_axis(touched.index), constant(touched, 0.0), rules)
    assert result["stopped"].iloc[1] and result["price_pnl"].iloc[1] == pytest.approx((6860 - 7000) * 0.04)

    gapped = bars_from_closes([7000, 6700, 6700], opens=[7000, 6750, 6700], lows=[7000, 6650, 6700])
    result = simulate(gapped, constant(gapped, 1.0), variance.set_axis(gapped.index), constant(gapped, 0.0), rules)
    assert result["price_pnl"].iloc[1] == pytest.approx((6750 - 7000) * 0.04)  # filled at the open, below the stop
    assert result["size"].iloc[1] == 0 and result["size"].iloc[2] == 0  # no re-entry while the signal stays long


def test_reentry_after_the_cooldown():
    closes = [7000, 6950] + [6950] * 8
    bars = bars_from_closes(closes, lows=[7000, 6800] + [6950] * 8)
    rules = replace(RULES, fixed_size=0.04, costs=NO_COSTS)
    result = simulate(bars, constant(bars, 1.0), constant(bars, 0.01**2), constant(bars, 0.0), rules)
    # stopped at session 1, then out for sessions 1-5 (five decisions), back in at the sixth
    assert result["stopped"].iloc[1]
    assert (result["size"].iloc[1:6] == 0).all()
    assert result["size"].iloc[6] == 0.04


def test_kill_switch_closes_the_book_for_good():
    closes = [7000, 6000, 5000, 5000, 6000, 7000]
    bars = bars_from_closes(closes, lows=closes)
    rules = replace(RULES, fixed_size=5.0, stop_sd=100.0, max_leverage=100.0, daily_loss_limit=1.0, costs=NO_COSTS)
    result = simulate(bars, constant(bars, 1.0), constant(bars, 0.01**2), constant(bars, 0.0), rules)
    assert result["killed"].iloc[1]  # lost £5,000 on a £500 book: well past the 25% kill switch
    assert (result["size"].iloc[1:] == 0).all()


def test_summary_counts_costs_and_holds():
    bars = bars_from_closes([7000 + step for step in range(30)], spread=0.8)
    rules = replace(RULES, fixed_size=0.04)
    result = simulate(bars, constant(bars, 1.0), constant(bars, 0.01**2), constant(bars, 0.04), rules)
    summary = summarise(result, rules)
    assert summary["spread"] == pytest.approx(-0.04 * 0.4)  # one entry, never closed
    assert summary["funding"] < 0 < summary["dividends"]
    assert summary["entries_per_year"] > 0 and summary["days_in_market"] > 0.9


def test_signals_use_only_the_past():
    generator = np.random.default_rng(1)
    bars = bars_from_closes(7000 * np.exp(np.cumsum(generator.normal(0, 0.01, 300))))
    variance = constant(bars, 0.01**2)
    for make_signal in (signals.momentum, signals.reversal):
        original = make_signal(bars, forecast_variance=variance)
        shocked_bars = bars.copy()
        shocked_bars.iloc[200:] *= 1.5
        shocked = make_signal(shocked_bars, forecast_variance=variance)
        pd.testing.assert_series_equal(original.iloc[:200], shocked.iloc[:200])
    assert set(np.unique(signals.momentum(bars))) <= {-1.0, -1 / 3, 0.0, 1 / 3, 1.0}
