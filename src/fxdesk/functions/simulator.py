"""Day-by-day simulation of the US 500 book at IG's real terms: £/pt sizes, the £0.04 minimum, stops, costs and limits.

Timing, fixed in advance: a decision uses data up to a session's close and trades at that close (the review runs at
15:45 New York, just before it), paying half the spread. The position then earns the next session's move, its stop
is checked against that session's low or high (a gap through the stop fills at the open), and carry is charged for
the calendar nights in between.

Sizing (vol targeting): size = strength x target_vol x equity / (forecast annual vol x level), in £/pt, rounded down
to IG's 0.01 step and capped at max_leverage. A size below the £0.04 minimum is rounded up to the minimum if it's at
least half of it, otherwise no position. With £500 this makes sizing close to on/off.

Risk rules (the risk layer, in simplified daily form):
  stop        every position carries a stop stop_sd daily standard deviations from its entry
  after stop  no re-entry in the same direction for reentry_cooldown sessions, or until the signal changes sign or
              goes flat (a rule of "until the signal changes" alone would keep an always-long book out for good)
  daily loss  a session losing more than daily_loss_limit of equity closes the book at that close
  kill switch a drawdown beyond drawdown_kill from the equity peak closes the book for good
"""

import math
from dataclasses import dataclass, field

import pandas as pd

from fxdesk.functions.costs import CostAssumptions, carry, spread_cost
from fxdesk.functions.vol_measures import TRADING_DAYS


@dataclass(frozen=True)
class BookRules:
    capital: float = 500.0
    target_vol: float = 0.15  # a year, of equity
    min_size: float = 0.04  # £/pt, IG's minimum on the US 500
    size_step: float = 0.01
    max_leverage: float = 1.5  # notional / equity
    stop_sd: float = 2.0
    reentry_cooldown: int = 5  # sessions after a stop before the same direction may be re-entered
    daily_loss_limit: float = 0.03
    drawdown_kill: float = 0.25
    fixed_size: float | None = None  # set to skip vol targeting and hold this size (the "always long" baseline)
    costs: CostAssumptions = field(default_factory=CostAssumptions)


def round_size(raw_size: float, rules: BookRules) -> float:
    """A raw £/pt size, signed, on IG's grid: whole steps, the minimum or nothing."""
    magnitude = math.floor(abs(raw_size) / rules.size_step + 1e-9) * rules.size_step
    if magnitude < rules.min_size:
        magnitude = rules.min_size if abs(raw_size) >= rules.min_size / 2 else 0.0
    return math.copysign(round(magnitude, 4), raw_size) if magnitude else 0.0


def target_size(strength: float, equity: float, level: float, daily_variance: float, rules: BookRules) -> float:
    if strength == 0 or equity <= 0 or not daily_variance or daily_variance != daily_variance:
        return 0.0
    if rules.fixed_size is not None:
        return math.copysign(rules.fixed_size, strength)
    annual_vol = math.sqrt(daily_variance * TRADING_DAYS)
    raw = strength * rules.target_vol * equity / (annual_vol * level)
    cap = rules.max_leverage * equity / level
    return round_size(max(-cap, min(cap, raw)), rules)


def simulate(bars: pd.DataFrame, signal: pd.Series, forecast_variance: pd.Series, benchmark: pd.Series, rules: BookRules = BookRules()) -> pd.DataFrame:
    """bars: open, high, low, close, spread per session; signal: desired strength -1..1 decided at each close;
    forecast_variance: next-day variance forecast made at each close; benchmark: funding rate per session (decimal)."""
    sessions = bars.index
    equity = peak = rules.capital
    size = 0.0
    stop_level = None
    blocked_direction = 0  # after a stop: the direction we may not re-enter yet
    blocked_sessions_left = 0
    killed = False
    records = []

    for position, session in enumerate(sessions):
        bar = bars.iloc[position]
        price_pnl = funding = dividends = spread_paid = 0.0
        stopped = False

        # 1. the position carried in from the previous close earns this session
        if position > 0 and size != 0:
            previous_close = bars["close"].iloc[position - 1]
            calendar_days = (session - sessions[position - 1]).days
            funding, dividends = carry(size, previous_close, calendar_days, benchmark.iloc[position - 1], rules.costs)
            hit = (size > 0 and bar["low"] <= stop_level) or (size < 0 and bar["high"] >= stop_level)
            if hit:
                gapped = (size > 0 and bar["open"] <= stop_level) or (size < 0 and bar["open"] >= stop_level)
                exit_level = bar["open"] if gapped else stop_level
                price_pnl = (exit_level - previous_close) * size
                spread_paid += spread_cost(size, bar["spread"], rules.costs)
                blocked_direction, blocked_sessions_left = (1 if size > 0 else -1), rules.reentry_cooldown
                size, stop_level, stopped = 0.0, None, True
            else:
                price_pnl = (bar["close"] - previous_close) * size

        day_pnl = price_pnl + funding + dividends + spread_paid
        start_equity = equity
        equity += day_pnl
        peak = max(peak, equity)

        # 2. the decision at this close, through the risk rules
        strength = float(signal.iloc[position]) if signal.iloc[position] == signal.iloc[position] else 0.0
        if blocked_direction and not stopped:
            blocked_sessions_left -= 1
        if blocked_direction and (blocked_sessions_left <= 0 or strength == 0 or (strength > 0) != (blocked_direction > 0)):
            blocked_direction = 0
        if killed or equity <= 0 or (peak - equity) / peak > rules.drawdown_kill:
            killed = True
            strength = 0.0
        if start_equity > 0 and day_pnl < -rules.daily_loss_limit * start_equity:
            strength = 0.0  # stand aside after a bad day; the signal can bring the book back tomorrow
        if blocked_direction and (strength > 0) == (blocked_direction > 0):
            strength = 0.0
        new_size = target_size(strength, equity, bar["close"], forecast_variance.iloc[position], rules)

        # 3. trade at the close
        traded = new_size != size
        if traded:
            trade_cost = spread_cost(new_size - size, bar["spread"], rules.costs)
            spread_paid += trade_cost
            equity += trade_cost
            if new_size != 0:
                daily_sd_points = bar["close"] * math.sqrt(forecast_variance.iloc[position])
                stop_level = bar["close"] - math.copysign(rules.stop_sd * daily_sd_points, new_size)
            else:
                stop_level = None
            size = new_size

        records.append({"session": session, "equity": equity, "size": size, "price_pnl": price_pnl, "funding": funding, "dividends": dividends, "spread": spread_paid, "stopped": stopped, "traded": traded, "killed": killed, "stop_level": stop_level, "close": bar["close"]})

    return pd.DataFrame(records).set_index("session")


def summarise(result: pd.DataFrame, rules: BookRules) -> dict:
    """Headline numbers for one simulated book."""
    equity = result["equity"]
    daily_returns = equity.pct_change().fillna(equity.iloc[0] / rules.capital - 1)
    years = max(len(result) / TRADING_DAYS, 1e-9)
    drawdown = 1 - equity / equity.cummax()
    in_market = result["size"].shift(1).fillna(0) != 0
    entries = ((result["size"] != 0) & (result["size"].shift(1).fillna(0) == 0)).sum()
    volatility = daily_returns.std() * math.sqrt(TRADING_DAYS)
    return {
        "final_equity": round(float(equity.iloc[-1]), 2),
        "total_return": float(equity.iloc[-1] / rules.capital - 1),
        "annual_return": float((equity.iloc[-1] / rules.capital) ** (1 / years) - 1) if equity.iloc[-1] > 0 else -1.0,
        "annual_vol": float(volatility),
        "sharpe": float(daily_returns.mean() / daily_returns.std() * math.sqrt(TRADING_DAYS)) if daily_returns.std() > 0 else 0.0,
        "max_drawdown": float(drawdown.max()),
        "days_in_market": float(in_market.mean()),
        "entries_per_year": float(entries / years),
        "average_hold_days": float(in_market.sum() / entries) if entries else 0.0,
        "stops_hit": int(result["stopped"].sum()),
        "price_pnl": float(result["price_pnl"].sum()),
        "funding": float(result["funding"].sum()),
        "dividends": float(result["dividends"].sum()),
        "spread": float(result["spread"].sum()),
        "killed": bool(result["killed"].iloc[-1]),
    }
