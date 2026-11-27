"""Daily variance measured from OHLC bars, the target and inputs for the vol models.

IG's US 500 trades almost round the clock (closed 22:00-23:00 UK), so a daily bar's high-low range covers nearly the
whole day. Range-based estimators use that range and are several times less noisy than a squared daily return:

    Parkinson      (ln H/L)^2 / (4 ln 2)
    Garman-Klass   0.5 (ln H/L)^2 - (2 ln 2 - 1)(ln C/O)^2
    daily variance Garman-Klass plus the squared gap from the previous close to the open (mostly the weekend gap)

Everything here is per-day variance in log-return units; annualised vol is sqrt(252 * variance).
"""

import numpy as np
import pandas as pd

TRADING_DAYS = 252
VARIANCE_FLOOR = 1e-8  # (0.01% a day)^2: keeps logs finite on a rare flat bar


def log_returns(frame: pd.DataFrame) -> pd.Series:
    return np.log(frame["close"]).diff()


def parkinson_variance(frame: pd.DataFrame) -> pd.Series:
    return np.log(frame["high"] / frame["low"]) ** 2 / (4 * np.log(2))


def garman_klass_variance(frame: pd.DataFrame) -> pd.Series:
    range_term = 0.5 * np.log(frame["high"] / frame["low"]) ** 2
    drift_term = (2 * np.log(2) - 1) * np.log(frame["close"] / frame["open"]) ** 2
    return range_term - drift_term


def daily_variance(frame: pd.DataFrame) -> pd.Series:
    gap = np.log(frame["open"] / frame["close"].shift(1)).fillna(0.0)
    return (garman_klass_variance(frame) + gap**2).clip(lower=VARIANCE_FLOOR).rename("daily_variance")


def vix_daily_variance(frame: pd.DataFrame) -> pd.Series:
    # the VIX is 30-day implied vol in annual percent; as a per-day variance it sits on the same scale as daily_variance
    return ((frame["vix"] / 100) ** 2 / TRADING_DAYS).rename("vix_variance")


def annualised_vol(variance: pd.Series | float) -> pd.Series | float:
    return np.sqrt(TRADING_DAYS * variance)
