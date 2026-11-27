"""Directional signals for the US 500, each a strength in -1..1 decided at a session's close from data up to it.

Settings are fixed in advance (the handover's rule: few parameters, chosen before testing):
  momentum   the average of the signs of the 20-, 60- and 120-session returns (time-series momentum)
  reversal   after a session moving more than 2 forecast standard deviations, bet against it for 3 sessions
"""

import numpy as np
import pandas as pd

MOMENTUM_LOOKBACKS = (20, 60, 120)
REVERSAL_THRESHOLD_SD = 2.0
REVERSAL_HOLD_SESSIONS = 3


def flat(bars: pd.DataFrame, **_) -> pd.Series:
    return pd.Series(0.0, index=bars.index)


def always_long(bars: pd.DataFrame, **_) -> pd.Series:
    return pd.Series(1.0, index=bars.index)


def momentum(bars: pd.DataFrame, **_) -> pd.Series:
    log_close = np.log(bars["close"])
    votes = pd.concat([np.sign(log_close - log_close.shift(lookback)) for lookback in MOMENTUM_LOOKBACKS], axis=1)
    return votes.mean(axis=1).fillna(0.0)


def momentum_long_only(bars: pd.DataFrame, **_) -> pd.Series:
    return momentum(bars).clip(lower=0.0)


def reversal(bars: pd.DataFrame, forecast_variance: pd.Series, **_) -> pd.Series:
    returns = np.log(bars["close"]).diff()
    expected_sd = np.sqrt(forecast_variance.shift(1))  # the forecast made the session before the move
    shock = np.where(returns.abs() > REVERSAL_THRESHOLD_SD * expected_sd, -np.sign(returns), 0.0)
    signal = np.zeros(len(bars))
    remaining, direction = 0, 0.0
    for position, value in enumerate(shock):
        if value != 0:
            remaining, direction = REVERSAL_HOLD_SESSIONS, value
        signal[position] = direction if remaining > 0 else 0.0
        remaining = max(remaining - 1, 0)
    return pd.Series(signal, index=bars.index)
