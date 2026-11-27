"""The Analysis page's numbers, all from market.db: price, volatility and its forecast, the option smile, sentiment,
and the state of the data collection."""

import math
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.stats import norm
from sqlalchemy import func, select

from fxdesk.functions import market_db
from fxdesk.functions.config import US500
from fxdesk.functions.market_data import load_daily_bars, us500_vix_frame
from fxdesk.functions.panel_backfill import panel_progress
from fxdesk.functions.vol_forecast import ewma_range, har_walk_forward, model_inputs
from fxdesk.functions.vol_measures import annualised_vol

from backend.database import market_engine

PERIOD_YEARS = {"6M": 0.5, "1Y": 1, "3Y": 3, "5Y": 5, "ALL": 100}
REALISED_WINDOW = 21
MONTHS = {name: number for number, name in enumerate(["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], start=1)}


def _since(period: str) -> pd.Timestamp:
    years = PERIOD_YEARS.get(period, 1)
    return pd.Timestamp.today().normalize() - pd.Timedelta(days=int(365 * years))


def _dates(index) -> list[str]:
    return [timestamp.strftime("%Y-%m-%d") for timestamp in index]


def _values(series: pd.Series, digits: int = 2) -> list[float | None]:
    return [None if pd.isna(value) else round(float(value), digits) for value in series]


# --- price -------------------------------------------------------------


def price(period: str = "1Y") -> dict:
    frame = us500_vix_frame(market_engine())
    frame = frame[frame.index >= _since(period)]
    returns = np.log(frame["close"]).diff()
    return {
        "dates": _dates(frame.index),
        "open": _values(frame["open"]),
        "high": _values(frame["high"]),
        "low": _values(frame["low"]),
        "close": _values(frame["close"]),
        "spread": _values(frame["spread"]),
        "latest": {"date": frame.index[-1].strftime("%Y-%m-%d"), "close": round(float(frame["close"].iloc[-1]), 2), "change_percent": round(float(returns.iloc[-1] * 100), 2)} if len(frame) > 1 else None,
    }


# --- volatility --------------------------------------------------------


def volatility(period: str = "1Y") -> dict:
    """Realised vol (21-day, range-based) against the VIX family, plus today's forecasts."""
    engine = market_engine()
    frame = us500_vix_frame(engine)
    inputs = model_inputs(frame)
    realised = annualised_vol(inputs["variance"].rolling(REALISED_WINDOW).mean()) * 100

    term_structure = {}
    for symbol in ("VIX9D", "VIX3M"):
        series = load_daily_bars(engine, f"CBOE:{symbol}", "CBOE")["close"]
        term_structure[symbol] = series.reindex(inputs.index).ffill()

    shown = inputs.index >= _since(period)
    return {
        "dates": _dates(inputs.index[shown]),
        "realised_21d": _values(realised[shown]),
        "vix": _values(frame["vix"].reindex(inputs.index)[shown]),
        "vix9d": _values(term_structure["VIX9D"][shown]),
        "vix3m": _values(term_structure["VIX3M"][shown]),
        "forecast": vol_forecast(frame),
    }


def vol_forecast(frame: pd.DataFrame | None = None) -> dict:
    """HAR+VIX (the model that passed the phase 4 gate), fitted on all history, forecasting from the latest day."""
    if frame is None:
        frame = us500_vix_frame(market_engine())
    inputs = model_inputs(frame)
    latest_origin = len(inputs) - 1
    har = har_walk_forward(inputs, with_vix=True, first_origin=latest_origin, refit_every=1).iloc[-1]
    ewma = ewma_range(inputs).iloc[-1]
    return {
        "as_of": inputs.index[-1].strftime("%Y-%m-%d"),
        "model": "HAR + VIX",
        "next_day": round(float(annualised_vol(har["f1"]) * 100), 1),
        "next_day_low": round(float(annualised_vol(har["lo1"]) * 100), 1),
        "next_day_high": round(float(annualised_vol(har["hi1"]) * 100), 1),
        "next_week": round(float(annualised_vol(har["f5"] / 5) * 100), 1),
        "ewma_next_day": round(float(annualised_vol(ewma["f1"]) * 100), 1),
        "vix": round(float(np.sqrt(inputs["vix_variance"].iloc[-1] * 252) * 100), 1),
        # one standard deviation of tomorrow's move, in index points: what a stop distance is measured against
        "next_day_move_points": round(float(frame["close"].iloc[-1] * np.sqrt(har["f1"])), 1),
    }


# --- options -----------------------------------------------------------


def expiry_date(label: str) -> date | None:
    """IG's expiry labels: "27-NOV-26" is a day; "DEC-26" is a monthly, which expires on the third Friday."""
    parts = label.upper().split("-")
    try:
        if len(parts) == 3:
            return date(2000 + int(parts[2]), MONTHS[parts[1]], int(parts[0]))
        if len(parts) == 2:
            year, month = 2000 + int(parts[1]), MONTHS[parts[0]]
            first = date(year, month, 1)
            return first + timedelta(days=(4 - first.weekday()) % 7 + 14)
    except (KeyError, ValueError):
        return None
    return None


def black76_price(forward: float, strike: float, years: float, rate: float, vol: float, is_call: bool) -> float:
    d1 = (math.log(forward / strike) + 0.5 * vol**2 * years) / (vol * math.sqrt(years))
    d2 = d1 - vol * math.sqrt(years)
    discount = math.exp(-rate * years)
    if is_call:
        return discount * (forward * norm.cdf(d1) - strike * norm.cdf(d2))
    return discount * (strike * norm.cdf(-d2) - forward * norm.cdf(-d1))


def implied_vol(price_value: float, forward: float, strike: float, years: float, rate: float, is_call: bool) -> float | None:
    intrinsic = math.exp(-rate * years) * max(forward - strike if is_call else strike - forward, 0.0)
    if price_value is None or years <= 0 or price_value <= intrinsic + 1e-6:
        return None
    try:
        return brentq(lambda vol: black76_price(forward, strike, years, rate, vol, is_call) - price_value, 1e-3, 5.0)
    except ValueError:
        return None


def latest_rate(engine) -> float:
    sofr = load_daily_bars(engine, "FRED:SOFR", "FRED")["close"]
    return float(sofr.iloc[-1]) / 100 if len(sofr) else 0.04


def options(expiry: str | None = None) -> dict:
    """The latest option snapshot for one expiry: mid prices by strike and an approximate implied-vol smile."""
    engine = market_engine()
    table = market_db.option_quotes
    with engine.connect() as connection:
        latest_time = connection.execute(select(func.max(table.c.taken_at))).scalar()
        if latest_time is None:
            return {"taken_at": None, "expiries": [], "expiry": None, "strikes": []}
        quotes = pd.DataFrame(connection.execute(select(table).where(table.c.taken_at == latest_time)).mappings().all())

    quotes["expiry_date"] = quotes["expiry"].map(expiry_date)
    quotes["mid"] = (quotes["bid"] + quotes["offer"]) / 2
    expiries = sorted({label for label in quotes["expiry"] if expiry_date(label) and expiry_date(label) > latest_time.date()}, key=expiry_date)
    chosen = expiry if expiry in expiries else (expiries[0] if expiries else None)
    spot = float((quotes["underlying_bid"].iloc[0] + quotes["underlying_offer"].iloc[0]) / 2)
    result = {"taken_at": latest_time.isoformat(timespec="minutes"), "spot": round(spot, 2), "expiries": [{"label": label, "date": expiry_date(label).isoformat()} for label in expiries], "expiry": chosen, "strikes": []}
    if chosen is None:
        return result

    chain = quotes[quotes["expiry"] == chosen].pivot_table(index="strike", columns="option_type", values=["mid", "bid", "offer"])
    # time to expiry: options settle on the expiry morning, so measure to 14:30 UTC that day
    expires_at = datetime.combine(expiry_date(chosen), datetime.min.time()) + timedelta(hours=14, minutes=30)
    years = max((expires_at - latest_time).total_seconds(), 3600) / (365.25 * 24 * 3600)
    rate = latest_rate(engine)

    # forward from put-call parity at the strike nearest spot (C - P = discount * (F - K)): no dividend assumption needed
    strikes = chain.index.to_numpy()
    has_both = chain[("mid", "CALL")].notna() & chain[("mid", "PUT")].notna() if ("mid", "CALL") in chain and ("mid", "PUT") in chain else pd.Series(False, index=chain.index)
    if has_both.any():
        atm_strike = min(strikes[has_both.to_numpy()], key=lambda strike: abs(strike - spot))
        forward = atm_strike + math.exp(rate * years) * (chain.loc[atm_strike, ("mid", "CALL")] - chain.loc[atm_strike, ("mid", "PUT")])
    else:
        forward = spot

    rows = []
    for strike in strikes:
        call_mid = chain.loc[strike].get(("mid", "CALL"))
        put_mid = chain.loc[strike].get(("mid", "PUT"))
        # the smile uses out-of-the-money options, which are the liquid ones: puts below the forward, calls above
        otm_is_call = strike >= forward
        otm_mid = call_mid if otm_is_call else put_mid
        vol = implied_vol(None if pd.isna(otm_mid) else float(otm_mid), forward, float(strike), years, rate, otm_is_call)
        rows.append(
            {
                "strike": float(strike),
                "call_mid": None if pd.isna(call_mid) else round(float(call_mid), 2),
                "put_mid": None if pd.isna(put_mid) else round(float(put_mid), 2),
                "call_spread": _spread(chain, strike, "CALL"),
                "put_spread": _spread(chain, strike, "PUT"),
                "implied_vol": None if vol is None else round(vol * 100, 2),
            }
        )
    result.update({"forward": round(forward, 2), "years": round(years, 4), "rate": rate, "strikes": rows})
    return result


def _spread(chain: pd.DataFrame, strike: float, option_type: str) -> float | None:
    try:
        spread = chain.loc[strike, ("offer", option_type)] - chain.loc[strike, ("bid", option_type)]
    except KeyError:
        return None
    return None if pd.isna(spread) else round(float(spread), 2)


# --- sentiment and data status -----------------------------------------


def sentiment() -> dict:
    table = market_db.sentiment
    with market_engine().connect() as connection:
        rows = connection.execute(select(table.c.market_id, table.c.taken_at, table.c.long_percent).order_by(table.c.taken_at)).all()
    series: dict[str, dict] = {}
    for market_id, taken_at, long_percent in rows:
        entry = series.setdefault(market_id, {"times": [], "long_percent": []})
        entry["times"].append(taken_at.isoformat(timespec="minutes"))
        entry["long_percent"].append(long_percent)
    return {"markets": series}


def data_status() -> dict:
    engine = market_engine()
    runs_table = market_db.collector_runs
    with engine.connect() as connection:
        runs = connection.execute(select(runs_table).order_by(runs_table.c.run_id.desc()).limit(10)).mappings().all()
        us500_latest = market_db.latest_bar_date(connection, US500.epic, "IG")
    progress = panel_progress(engine)
    return {
        "runs": [{**run, "started_at": run["started_at"].isoformat(timespec="minutes"), "finished_at": run["finished_at"].isoformat(timespec="minutes") if run["finished_at"] else None} for run in runs],
        "us500_latest": us500_latest.isoformat() if us500_latest else None,
        "table_rows": market_db.table_row_counts(engine),
        "panel": [{**row, "earliest": row["earliest"].isoformat() if row["earliest"] else None, "latest": row["latest"].isoformat() if row["latest"] else None} for row in progress],
        "panel_complete": sum(1 for row in progress if row["complete"]),
    }
