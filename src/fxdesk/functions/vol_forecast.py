"""Volatility forecasts for the US 500: next-day and next-week variance, made walk-forward.

Every setting below is fixed in advance, per the handover's evaluation rules, and is not tuned on the results:
  EWMA decay 0.94 (RiskMetrics), HAR lags 1, 5 and 22 days, a 3-year first training window, refits every 21 sessions.

Walk-forward means: at each refit date t, parameters are estimated only from rows whose target is known by t; those
parameters then forecast the next 21 origins, each from data up to its own origin. Nothing after an origin is used.

Models
  ewma_returns  EWMA of squared close-to-close returns: the handover's baseline
  ewma_range    EWMA of the range-based daily variance: a stronger baseline on the same input HAR gets
  har           log-HAR on range-based daily variance (Corsi 2009), daily, weekly and monthly averages
  har_vix       log-HAR plus the VIX's implied daily variance as a regressor
  gjr_garch     GJR-GARCH(1,1) with Student-t errors on daily returns (asymmetric: falls move vol more than rises)

Output per origin date t: f1 (variance for t+1), f5 (summed variance for t+1..t+5), and for the HAR models an 80%
interval for t+1 (lo1, hi1) from the spread of their own training residuals.
"""

import numpy as np
import pandas as pd
from arch import arch_model

from fxdesk.functions.vol_measures import daily_variance, log_returns, vix_daily_variance

EWMA_DECAY = 0.94
HAR_LAGS = (1, 5, 22)
FIRST_TRAINING_SESSIONS = 756  # about 3 years
REFIT_EVERY = 21  # about a month
INTERVAL_QUANTILES = (0.10, 0.90)
FORECAST_COLUMNS = ["f1", "f5", "lo1", "hi1"]


def model_inputs(frame: pd.DataFrame) -> pd.DataFrame:
    """returns, range-based daily variance and the VIX's daily variance, from a us500_vix_frame."""
    inputs = pd.DataFrame({"returns": log_returns(frame), "variance": daily_variance(frame), "vix_variance": vix_daily_variance(frame)})
    return inputs.iloc[1:]  # the first day has no return


# --- EWMA --------------------------------------------------------------


def ewma_forecasts(series: pd.Series, decay: float = EWMA_DECAY) -> pd.DataFrame:
    # s_t = decay * s_(t-1) + (1 - decay) * x_t is the forecast for t+1; flat across the week
    values = series.to_numpy()
    smoothed = np.empty_like(values)
    smoothed[0] = np.nanmean(values[:22])
    for position in range(1, len(values)):
        smoothed[position] = decay * smoothed[position - 1] + (1 - decay) * values[position]
    return pd.DataFrame({"f1": smoothed, "f5": 5 * smoothed, "lo1": np.nan, "hi1": np.nan}, index=series.index)


def ewma_returns(inputs: pd.DataFrame, **_) -> pd.DataFrame:
    return ewma_forecasts(inputs["returns"] ** 2)


def ewma_range(inputs: pd.DataFrame, **_) -> pd.DataFrame:
    return ewma_forecasts(inputs["variance"])


# --- HAR ---------------------------------------------------------------


def har_features(inputs: pd.DataFrame, with_vix: bool) -> pd.DataFrame:
    daily, weekly, monthly = HAR_LAGS
    variance = inputs["variance"]
    features = pd.DataFrame(
        {
            "constant": 1.0,
            "log_daily": np.log(variance.rolling(daily).mean()),
            "log_weekly": np.log(variance.rolling(weekly).mean()),
            "log_monthly": np.log(variance.rolling(monthly).mean()),
        },
        index=inputs.index,
    )
    if with_vix:
        features["log_vix"] = np.log(inputs["vix_variance"])
    return features


def har_targets(inputs: pd.DataFrame) -> pd.DataFrame:
    variance = inputs["variance"]
    # y1: log variance of the next day; y5: log of the average variance over the next five days
    next_week_mean = variance[::-1].rolling(5).mean()[::-1].shift(-1)
    return pd.DataFrame({"y1": np.log(variance.shift(-1)), "y5": np.log(next_week_mean)}, index=inputs.index)


def _fit_ols(features: np.ndarray, target: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    usable = ~np.isnan(features).any(axis=1) & ~np.isnan(target)
    coefficients, *_ = np.linalg.lstsq(features[usable], target[usable], rcond=None)
    residuals = target[usable] - features[usable] @ coefficients
    return coefficients, residuals


def har_walk_forward(inputs: pd.DataFrame, with_vix: bool, first_origin: int = FIRST_TRAINING_SESSIONS, refit_every: int = REFIT_EVERY) -> pd.DataFrame:
    features = har_features(inputs, with_vix).to_numpy()
    targets = har_targets(inputs)
    y1, y5 = targets["y1"].to_numpy(), targets["y5"].to_numpy()
    forecasts = np.full((len(inputs), 4), np.nan)

    for refit_origin in range(first_origin, len(inputs), refit_every):
        # rows whose target was known at the refit origin: a 1-day target needs s+1 <= t, a 5-day one s+5 <= t
        beta1, residuals1 = _fit_ols(features[: refit_origin], y1[: refit_origin])
        beta5, residuals5 = _fit_ols(features[: refit_origin - 4], y5[: refit_origin - 4])
        low_quantile, high_quantile = np.quantile(residuals1, INTERVAL_QUANTILES)
        # exp of a log forecast is the median; adding half the residual variance gives the mean
        mean_shift1, mean_shift5 = residuals1.var() / 2, residuals5.var() / 2

        block = slice(refit_origin, min(refit_origin + refit_every, len(inputs)))
        log_forecast1 = features[block] @ beta1
        log_forecast5 = features[block] @ beta5
        forecasts[block, 0] = np.exp(log_forecast1 + mean_shift1)
        forecasts[block, 1] = 5 * np.exp(log_forecast5 + mean_shift5)
        forecasts[block, 2] = np.exp(log_forecast1 + low_quantile)
        forecasts[block, 3] = np.exp(log_forecast1 + high_quantile)

    return pd.DataFrame(forecasts, index=inputs.index, columns=FORECAST_COLUMNS)


def har(inputs: pd.DataFrame, **settings) -> pd.DataFrame:
    return har_walk_forward(inputs, with_vix=False, **settings)


def har_vix(inputs: pd.DataFrame, **settings) -> pd.DataFrame:
    return har_walk_forward(inputs, with_vix=True, **settings)


# --- GARCH -------------------------------------------------------------


def gjr_garch(inputs: pd.DataFrame, first_origin: int = FIRST_TRAINING_SESSIONS, refit_every: int = REFIT_EVERY) -> pd.DataFrame:
    returns_percent = inputs["returns"] * 100  # arch fits better on percent returns
    forecasts = np.full((len(inputs), 4), np.nan)

    for refit_origin in range(first_origin, len(inputs), refit_every):
        block_end = min(refit_origin + refit_every, len(inputs))
        model = arch_model(returns_percent.iloc[:block_end], mean="Constant", vol="GARCH", p=1, o=1, q=1, dist="t")
        # estimate on observations up to and including the refit origin; the block is then filtered with fixed parameters
        fitted = model.fit(last_obs=refit_origin + 1, disp="off", options={"maxiter": 500})
        variance_paths = fitted.forecast(horizon=5, start=refit_origin, reindex=False).variance.to_numpy() / 100**2
        forecasts[refit_origin:block_end, 0] = variance_paths[:, 0]
        forecasts[refit_origin:block_end, 1] = variance_paths.sum(axis=1)

    return pd.DataFrame(forecasts, index=inputs.index, columns=FORECAST_COLUMNS)


MODELS = {"ewma_returns": ewma_returns, "ewma_range": ewma_range, "har": har, "har_vix": har_vix, "gjr_garch": gjr_garch}
BASELINES = ("ewma_returns", "ewma_range")
