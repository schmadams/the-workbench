"""Out-of-sample evaluation of the vol forecasts: the phase 4 gate "vol model beats EWMA out of sample".

Scoring, fixed in advance:
  QLIKE   y/f - ln(y/f) - 1 on variance: the standard loss for vol forecasts, because it ranks models correctly even
          when the realised measure is noisy (Patton 2011). Lower is better; 0 is perfect.
  RMSE    on annualised vol, in vol points: easier to read, less reliable for ranking.
  DM      Diebold-Mariano t-statistic of the QLIKE difference against the stronger EWMA baseline, Newey-West errors.
          Below about -2 means the model is significantly better.
  80% cover  how often the next day's realised variance fell inside the model's 80% interval (should be near 80%).

The realised target is the range-based daily variance (vol_measures.daily_variance) of the day(s) after the origin.

    uv run python -m fxdesk.functions.vol_evaluation      prints the table and writes a Plotly report to data/reports/
"""

from datetime import date

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import statsmodels.api as sm
from plotly.subplots import make_subplots

from fxdesk.functions import market_db
from fxdesk.functions.config import Settings
from fxdesk.functions.market_data import us500_vix_frame
from fxdesk.functions.vol_forecast import BASELINES, FIRST_TRAINING_SESSIONS, MODELS, model_inputs
from fxdesk.functions.vol_measures import annualised_vol

HORIZONS = {"1d": ("f1", 1), "5d": ("f5", 5)}


def realised_targets(inputs: pd.DataFrame) -> pd.DataFrame:
    variance = inputs["variance"]
    next_week_sum = variance[::-1].rolling(5).sum()[::-1].shift(-1)
    return pd.DataFrame({"1d": variance.shift(-1), "5d": next_week_sum}, index=inputs.index)


def qlike(realised: pd.Series, forecast: pd.Series) -> pd.Series:
    ratio = realised / forecast
    return ratio - np.log(ratio) - 1


def diebold_mariano(loss_model: pd.Series, loss_baseline: pd.Series, horizon: int) -> float:
    difference = (loss_model - loss_baseline).dropna()
    fit = sm.OLS(difference.to_numpy(), np.ones(len(difference))).fit(cov_type="HAC", cov_kwds={"maxlags": max(horizon, 5)})
    return float(fit.tvalues[0])


def run_all_models(inputs: pd.DataFrame) -> dict[str, pd.DataFrame]:
    return {name: model(inputs) for name, model in MODELS.items()}


def evaluate(inputs: pd.DataFrame, forecasts: dict[str, pd.DataFrame], first_origin: int = FIRST_TRAINING_SESSIONS) -> tuple[pd.DataFrame, dict]:
    targets = realised_targets(inputs).iloc[first_origin:]
    # score every model on exactly the same days: those where all models and both targets exist
    common_days = targets.dropna().index
    for frame in forecasts.values():
        common_days = common_days.intersection(frame.iloc[first_origin:][["f1", "f5"]].dropna().index)
    targets = targets.loc[common_days]

    losses = {horizon: {name: qlike(targets[horizon], frame.loc[common_days, column]) for name, frame in forecasts.items()} for horizon, (column, _) in HORIZONS.items()}
    # the bar to clear is whichever EWMA did better
    baseline = {horizon: min(BASELINES, key=lambda name: losses[horizon][name].mean()) for horizon in HORIZONS}

    rows = []
    for name, frame in forecasts.items():
        row = {"model": name}
        for horizon, (column, steps) in HORIZONS.items():
            model_loss = losses[horizon][name]
            baseline_loss = losses[horizon][baseline[horizon]]
            row[f"qlike_{horizon}"] = model_loss.mean()
            row[f"vs_best_ewma_{horizon}"] = model_loss.mean() / baseline_loss.mean() - 1
            row[f"dm_{horizon}"] = np.nan if name == baseline[horizon] else diebold_mariano(model_loss, baseline_loss, steps)
            vol_error = annualised_vol(frame.loc[common_days, column] / steps) - annualised_vol(targets[horizon] / steps)
            row[f"rmse_vol_{horizon}"] = float(np.sqrt((vol_error**2).mean()) * 100)
        lower, upper = frame.loc[common_days, "lo1"], frame.loc[common_days, "hi1"]
        row["cover_80"] = ((targets["1d"] >= lower) & (targets["1d"] <= upper)).mean() if lower.notna().all() else np.nan
        rows.append(row)

    table = pd.DataFrame(rows).set_index("model")
    details = {"common_days": common_days, "targets": targets, "losses": losses, "baseline": baseline}
    return table, details


def yearly_qlike_ratios(details: dict, horizon: str = "1d") -> pd.DataFrame:
    losses = pd.DataFrame(details["losses"][horizon])
    by_year = losses.groupby(losses.index.year).mean()
    return by_year.div(by_year[details["baseline"][horizon]], axis=0)


def report_figure(inputs: pd.DataFrame, forecasts: dict[str, pd.DataFrame], details: dict, best_model: str) -> go.Figure:
    days = details["common_days"]
    figure = make_subplots(rows=2, cols=1, shared_xaxes=False, vertical_spacing=0.12, row_heights=[0.62, 0.38], subplot_titles=("Next-day vol: realised (21-day average) and forecasts, annualised %", f"QLIKE by year relative to the best EWMA (below 1 = better), 1-day"))
    realised_smooth = annualised_vol(inputs["variance"].shift(-1).rolling(21, min_periods=5).mean()).loc[days] * 100
    figure.add_trace(go.Scatter(x=days, y=realised_smooth, name="realised (21d avg)", line={"color": "#9aa5b1", "width": 1.5}), row=1, col=1)
    baseline_name = details["baseline"]["1d"]
    for name, colour in ((baseline_name, "#f2994a"), (best_model, "#2f6fdf")):
        figure.add_trace(go.Scatter(x=days, y=annualised_vol(forecasts[name].loc[days, "f1"]) * 100, name=name, line={"color": colour, "width": 1.2}), row=1, col=1)
    figure.add_trace(go.Scatter(x=days, y=annualised_vol(inputs.loc[days, "vix_variance"]) * 100, name="VIX", line={"color": "#34a37a", "width": 1, "dash": "dot"}), row=1, col=1)

    ratios = yearly_qlike_ratios(details)
    for index, name in enumerate(n for n in ratios.columns if n != baseline_name):
        figure.add_trace(go.Bar(x=ratios.index.astype(str), y=ratios[name], name=f"{name} / best EWMA", marker_color=["#2f6fdf", "#d16ba5", "#e8a33d", "#34a37a"][index % 4]), row=2, col=1)
    figure.add_hline(y=1.0, line={"color": "#555", "width": 1, "dash": "dash"}, row=2, col=1)
    figure.update_layout(template="plotly_white", height=820, legend={"orientation": "h", "y": 1.06}, margin={"l": 60, "r": 20, "t": 80, "b": 40}, title="US 500 volatility forecasts, walk-forward out of sample")
    return figure


def main() -> None:
    settings = Settings()
    engine = market_db.make_engine(settings.market_db_path)
    frame = us500_vix_frame(engine)
    inputs = model_inputs(frame)
    print(f"US 500: {len(frame)} NYSE sessions {frame.index[0]:%Y-%m-%d} to {frame.index[-1]:%Y-%m-%d}; {frame.attrs['dropped_holiday_bars']} holiday bars dropped; sessions IG lacks: {frame.attrs['missing_sessions']}")

    forecasts = run_all_models(inputs)
    table, details = evaluate(inputs, forecasts)
    days = details["common_days"]
    print(f"Out of sample: {len(days)} days, {days[0]:%Y-%m-%d} to {days[-1]:%Y-%m-%d}; refit monthly on an expanding window\n")

    formatters = {column: "{:+.1%}".format for column in table.columns if column.startswith("vs_")} | {"cover_80": "{:.0%}".format}
    printable = table.copy()
    for column, formatter in formatters.items():
        printable[column] = printable[column].map(lambda value: "" if pd.isna(value) else formatter(value))
    with pd.option_context("display.width", 200, "display.float_format", "{:.3f}".format):
        print(printable)

    print(f"\nBest EWMA baseline: 1d {details['baseline']['1d']}, 5d {details['baseline']['5d']}")
    best_model = table["qlike_1d"].idxmin()
    beats = table.loc[best_model, "dm_1d"] < -2 if best_model not in details["baseline"].values() else False
    print(f"Best 1-day model: {best_model} ({table.loc[best_model, 'vs_best_ewma_1d']:+.1%} QLIKE vs best EWMA, DM {table.loc[best_model, 'dm_1d']:.1f}) -> gate {'passed' if beats else 'not passed'} on the 1-day horizon")
    print("\nQLIKE by year relative to the best EWMA (1-day):")
    print(yearly_qlike_ratios(details).round(2).to_string())

    report_dir = settings.data_dir / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / f"vol_forecast_{date.today():%Y%m%d}.html"
    report_figure(inputs, forecasts, details, best_model).write_html(report_path, include_plotlyjs="cdn")
    print(f"\nReport: {report_path}")


if __name__ == "__main__":
    main()
