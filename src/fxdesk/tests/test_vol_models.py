import numpy as np
import pandas as pd
import pytest

from fxdesk.functions import vol_forecast
from fxdesk.functions.market_data import nyse_sessions
from fxdesk.functions.vol_evaluation import evaluate, qlike, realised_targets
from fxdesk.functions.vol_measures import annualised_vol, daily_variance, garman_klass_variance, parkinson_variance


def synthetic_bars(sessions: int = 1000, seed: int = 7) -> pd.DataFrame:
    """A price path with clustered volatility, and OHLC bars around it."""
    generator = np.random.default_rng(seed)
    daily_vol = np.exp(np.cumsum(generator.normal(0, 0.05, sessions)) * 0.3) * 0.01
    returns = generator.normal(0, daily_vol)
    close = 5000 * np.exp(np.cumsum(returns))
    open_ = np.r_[5000, close[:-1]] * np.exp(generator.normal(0, daily_vol * 0.1))
    high = np.maximum(open_, close) * np.exp(np.abs(generator.normal(0, daily_vol * 0.5)))
    low = np.minimum(open_, close) * np.exp(-np.abs(generator.normal(0, daily_vol * 0.5)))
    index = pd.bdate_range("2016-01-04", periods=sessions)
    vix = annualised_vol(daily_vol**2) * 100 * 1.1
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "spread": 0.7, "vix": vix}, index=index)


def test_range_estimators_on_a_known_bar():
    bar = pd.DataFrame({"open": [100.0], "high": [102.0], "low": [99.0], "close": [101.0]})
    log_range = np.log(102 / 99)
    assert parkinson_variance(bar).iloc[0] == pytest.approx(log_range**2 / (4 * np.log(2)))
    assert garman_klass_variance(bar).iloc[0] == pytest.approx(0.5 * log_range**2 - (2 * np.log(2) - 1) * np.log(1.01) ** 2)


def test_daily_variance_adds_the_gap_and_never_hits_zero():
    bars = pd.DataFrame({"open": [100.0, 103.0], "high": [100.0, 103.0], "low": [100.0, 103.0], "close": [100.0, 103.0]})
    variance = daily_variance(bars)
    assert variance.iloc[0] == pytest.approx(1e-8)  # flat bar: floored
    assert variance.iloc[1] == pytest.approx(np.log(1.03) ** 2)  # all of the second day's variance is the gap


def test_ewma_recursion():
    series = pd.Series([1.0] * 22 + [2.0])
    forecasts = vol_forecast.ewma_forecasts(series, decay=0.9)
    assert forecasts["f1"].iloc[-1] == pytest.approx(0.9 * 1.0 + 0.1 * 2.0)
    assert forecasts["f5"].iloc[-1] == pytest.approx(5 * forecasts["f1"].iloc[-1])


@pytest.mark.parametrize("model_name", ["har", "har_vix", "gjr_garch"])
def test_forecasts_never_use_the_future(model_name):
    inputs = vol_forecast.model_inputs(synthetic_bars(900))
    settings = {"first_origin": 600, "refit_every": 50}
    model = vol_forecast.MODELS[model_name]
    original = model(inputs, **settings)

    # wreck everything after origin 700: forecasts made at or before 700 must not move
    shocked = inputs.copy()
    shocked.iloc[701:, :] *= 25
    after_shock = model(shocked, **settings)
    pd.testing.assert_frame_equal(original.iloc[:701], after_shock.iloc[:701])
    assert original.iloc[600:][["f1", "f5"]].notna().all().all()
    assert original.iloc[:600]["f1"].isna().all()


def test_har_beats_noise_on_clustered_vol_and_intervals_cover():
    inputs = vol_forecast.model_inputs(synthetic_bars(1500))
    forecasts = {name: model(inputs, first_origin=600, refit_every=50) if name != "ewma_returns" and name != "ewma_range" else model(inputs) for name, model in vol_forecast.MODELS.items() if name != "gjr_garch"}
    table, details = evaluate(inputs, forecasts, first_origin=600)
    assert table.loc["har", "qlike_1d"] < table.loc["ewma_returns", "qlike_1d"]
    assert 0.65 < table.loc["har", "cover_80"] < 0.95
    assert len(details["common_days"]) > 800


def test_qlike_is_zero_for_a_perfect_forecast_and_targets_look_forward():
    realised = pd.Series([1.0, 2.0])
    assert qlike(realised, realised).tolist() == [0.0, 0.0]
    inputs = pd.DataFrame({"variance": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0]})
    targets = realised_targets(inputs)
    assert targets["1d"].iloc[0] == 2.0
    assert targets["5d"].iloc[0] == 2 + 3 + 4 + 5 + 6
    assert np.isnan(targets["5d"].iloc[2])


def test_nyse_sessions_skip_us_holidays():
    sessions = nyse_sessions("2026-11-20", "2026-11-30")
    assert pd.Timestamp("2026-11-26") not in sessions  # Thanksgiving
    assert pd.Timestamp("2026-11-27") in sessions  # half day, still a session
