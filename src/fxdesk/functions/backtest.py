"""Backtests of the baselines and first signals on a £500 book, at IG's real minimums and with every cost.

The period starts where the HAR+VIX vol forecasts become out of sample (Dec 2019), since sizing and stops use them.
Everything is decided at the close from data up to it (simulator.py has the exact timing and risk rules).

    uv run python -m fxdesk.functions.backtest      prints the table and writes a Plotly report to data/reports/
"""

from dataclasses import replace
from datetime import date

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from fxdesk.functions import market_db, signals
from fxdesk.functions.config import Settings
from fxdesk.functions.costs import benchmark_rates, carry
from fxdesk.functions.market_data import us500_vix_frame
from fxdesk.functions.simulator import BookRules, simulate, summarise
from fxdesk.functions.vol_forecast import har_walk_forward, model_inputs

RULES = BookRules()
STRATEGIES = {
    "flat": (signals.flat, RULES),
    "always long (min size)": (signals.always_long, replace(RULES, fixed_size=RULES.min_size)),
    "long, vol-targeted": (signals.always_long, RULES),
    "momentum": (signals.momentum, RULES),
    "momentum, long only": (signals.momentum_long_only, RULES),
    "reversal": (signals.reversal, RULES),
}
COLOURS = ["#9aa5b1", "#2f6fdf", "#f2994a", "#34a37a", "#d16ba5", "#e8a33d"]


def prepare(engine) -> tuple[pd.DataFrame, pd.Series, pd.Series]:
    """Bars, next-day variance forecasts and funding benchmark over the out-of-sample period."""
    frame = us500_vix_frame(engine)
    inputs = model_inputs(frame)
    forecasts = har_walk_forward(inputs, with_vix=True)
    bars = frame.loc[inputs.index]
    keep = forecasts["f1"].notna()
    bars, forecast_variance = bars[keep], forecasts.loc[keep, "f1"]
    return bars, forecast_variance, benchmark_rates(engine, bars.index)


def run(bars: pd.DataFrame, forecast_variance: pd.Series, benchmark: pd.Series) -> dict[str, tuple[pd.DataFrame, dict]]:
    results = {}
    for name, (make_signal, rules) in STRATEGIES.items():
        signal = make_signal(bars, forecast_variance=forecast_variance)
        result = simulate(bars, signal, forecast_variance, benchmark, rules)
        results[name] = (result, summarise(result, rules))
    return results


def holding_cost_note(bars: pd.DataFrame, benchmark: pd.Series) -> str:
    """When does funding outgrow the spread, for the minimum bet at today's level and rates?"""
    level, rate = float(bars["close"].iloc[-1]), float(benchmark.iloc[-1])
    funding_per_night, dividends_per_night = carry(RULES.min_size, level, 1, rate, RULES.costs)
    round_trip = RULES.min_size * float(bars["spread"].median())
    nights = round_trip / -(funding_per_night + dividends_per_night) if funding_per_night + dividends_per_night < 0 else float("inf")
    return (
        f"Minimum long (£{RULES.min_size}/pt at {level:,.0f}, benchmark {rate:.2%} + {RULES.costs.funding_markup:.1%} markup, {RULES.costs.dividend_yield:.1%} dividends): "
        f"net carry £{-(funding_per_night + dividends_per_night):.3f} a night (£{-(funding_per_night + dividends_per_night) * 365:,.0f} a year, {-(funding_per_night + dividends_per_night) * 365 / RULES.capital:.1%} of £{RULES.capital:,.0f}); "
        f"a round-trip spread costs £{round_trip:.3f}, so carry outweighs the spread after {nights:.1f} nights."
    )


def report_figure(results: dict) -> go.Figure:
    figure = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.08, row_heights=[0.65, 0.35], subplot_titles=("Equity, £ (start £500)", "Drawdown from peak"))
    for colour, (name, (result, _)) in zip(COLOURS, results.items()):
        figure.add_trace(go.Scatter(x=result.index, y=result["equity"], name=name, line={"color": colour, "width": 1.6}), row=1, col=1)
        figure.add_trace(go.Scatter(x=result.index, y=-(1 - result["equity"] / result["equity"].cummax()) * 100, name=name, line={"color": colour, "width": 1}, showlegend=False), row=2, col=1)
    figure.update_yaxes(title_text="£", row=1, col=1)
    figure.update_yaxes(title_text="%", row=2, col=1)
    figure.update_layout(template="plotly_white", height=820, title="US 500 backtests on a £500 book, Dec 2019 onwards, after spread, funding and dividends", legend={"orientation": "h", "y": 1.06})
    return figure


def main() -> None:
    settings = Settings()
    engine = market_db.make_engine(settings.market_db_path)
    bars, forecast_variance, benchmark = prepare(engine)
    print(f"Backtest {bars.index[0]:%Y-%m-%d} to {bars.index[-1]:%Y-%m-%d}, {len(bars)} sessions, £{RULES.capital:,.0f} start, target vol {RULES.target_vol:.0%}, stop {RULES.stop_sd} sd")
    print(f"Assumed: funding benchmark + {RULES.costs.funding_markup:.1%} (to confirm with IG), dividends {RULES.costs.dividend_yield:.1%} a year, half the closing spread per trade\n")

    results = run(bars, forecast_variance, benchmark)
    table = pd.DataFrame({name: summary for name, (_, summary) in results.items()}).T
    percent = ["total_return", "annual_return", "annual_vol", "max_drawdown", "days_in_market"]
    pounds = ["final_equity", "price_pnl", "funding", "dividends", "spread"]
    printable = table.copy()
    for column in percent:
        printable[column] = printable[column].map(lambda value: f"{value:+.1%}" if column in ("total_return", "annual_return") else f"{value:.1%}")
    for column in pounds:
        printable[column] = printable[column].map(lambda value: f"£{value:,.2f}")
    for column in ("sharpe", "entries_per_year", "average_hold_days"):
        printable[column] = printable[column].map(lambda value: f"{value:.2f}")
    with pd.option_context("display.width", 250, "display.max_columns", 30):
        print(printable[["final_equity", "total_return", "annual_return", "annual_vol", "sharpe", "max_drawdown", "days_in_market", "entries_per_year", "average_hold_days", "stops_hit"]].to_string())
        print("\nWhere the money went (£):")
        print(printable[["price_pnl", "funding", "dividends", "spread"]].to_string())
    print("\n" + holding_cost_note(bars, benchmark))

    report_dir = settings.data_dir / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / f"backtest_{date.today():%Y%m%d}.html"
    report_figure(results).write_html(report_path, include_plotlyjs="cdn")
    print(f"\nReport: {report_path}")


if __name__ == "__main__":
    main()
