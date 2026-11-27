"""Reads market.db into pandas for modelling, on the US exchange calendar (NYSE sessions).

IG quotes the US 500 on US holidays too (thin futures-driven sessions); models use NYSE sessions only, so those days
are dropped here. A close-to-close return across a holiday simply spans it.
"""

from functools import cache

import exchange_calendars
import pandas as pd
from sqlalchemy import Engine, select

from fxdesk.functions import market_db
from fxdesk.functions.bar_cleaning import SOURCE_IG
from fxdesk.functions.cboe import SOURCE_CBOE, VIX_INSTRUMENT
from fxdesk.functions.config import US500

PRICE_COLUMNS = ["open", "high", "low", "close", "close_bid", "close_ask"]


@cache
def nyse_calendar():
    return exchange_calendars.get_calendar("XNYS")


def nyse_sessions(start, end) -> pd.DatetimeIndex:
    calendar = nyse_calendar()
    start = max(pd.Timestamp(start), calendar.first_session)
    end = min(pd.Timestamp(end), calendar.last_session)
    return pd.DatetimeIndex(calendar.sessions_in_range(start, end)).tz_localize(None)


def load_daily_bars(engine: Engine, instrument: str, source: str) -> pd.DataFrame:
    table = market_db.daily_bars
    query = select(table.c.trading_date, *[table.c[name] for name in PRICE_COLUMNS]).where(table.c.instrument == instrument, table.c.source == source).order_by(table.c.trading_date)
    with engine.connect() as connection:
        frame = pd.DataFrame(connection.execute(query).mappings().all())
    if frame.empty:
        return pd.DataFrame(columns=PRICE_COLUMNS, index=pd.DatetimeIndex([], name="trading_date"))
    frame["trading_date"] = pd.to_datetime(frame["trading_date"])
    return frame.set_index("trading_date").astype(float)


def us500_vix_frame(engine: Engine) -> pd.DataFrame:
    """US 500 bars on NYSE sessions, with the VIX close of the same day (VIX closes at 16:15 New York, before IG's bar ends).

    Columns: open, high, low, close (mid), spread (closing, points), vix (index level). Sessions IG has no bar for
    are left out and listed in frame.attrs["missing_sessions"].
    """
    us500 = load_daily_bars(engine, US500.epic, SOURCE_IG)
    vix = load_daily_bars(engine, VIX_INSTRUMENT, SOURCE_CBOE)
    sessions = nyse_sessions(us500.index.min(), us500.index.max())

    frame = us500.reindex(sessions)
    frame["spread"] = frame["close_ask"] - frame["close_bid"]
    frame["vix"] = vix["close"].reindex(sessions)
    frame = frame[["open", "high", "low", "close", "spread", "vix"]]

    missing = frame.index[frame["close"].isna()]
    frame = frame.dropna(subset=["open", "high", "low", "close"])
    frame["vix"] = frame["vix"].ffill()  # Cboe can be a day behind IG
    frame.index.name = "trading_date"
    frame.attrs["missing_sessions"] = list(missing.date)
    frame.attrs["dropped_holiday_bars"] = len(us500.index.difference(sessions))
    return frame
