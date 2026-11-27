"""Free daily series from Cboe (the VIX family) and FRED (rates, credit, the dollar), stored in market_db.daily_bars.

None of these count against IG's allowance. Cboe files hold a series' whole history, so each pull is complete; FRED is
asked for the last few months on a daily run and the full history on a backfill. Single-value series (FRED, VVIX, SKEW)
fill only the close.

    uv run python -m fxdesk.functions.free_series      pulls the full history of every series
"""

import csv
import io
import ssl
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import httpx
import truststore
from sqlalchemy.engine import Connection

from fxdesk.functions import market_db

CBOE_URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/{symbol}_History.csv"
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"


@dataclass(frozen=True)
class FreeSeries:
    instrument: str  # e.g. CBOE:VIX3M, FRED:DGS10
    source: str  # CBOE or FRED
    symbol: str
    description: str

    @property
    def is_cboe(self) -> bool:
        return self.source == "CBOE"


FREE_SERIES: tuple[FreeSeries, ...] = (
    FreeSeries("CBOE:VIX9D", "CBOE", "VIX9D", "9-day implied vol, from 2011"),
    FreeSeries("CBOE:VIX3M", "CBOE", "VIX3M", "3-month implied vol, from 2009"),
    FreeSeries("CBOE:VIX6M", "CBOE", "VIX6M", "6-month implied vol, from 2008"),
    FreeSeries("CBOE:VVIX", "CBOE", "VVIX", "vol of the VIX, from 2006"),
    FreeSeries("CBOE:SKEW", "CBOE", "SKEW", "tail-risk pricing in S&P options, from 1990"),
    FreeSeries("FRED:DGS2", "FRED", "DGS2", "2-year Treasury yield, %"),
    FreeSeries("FRED:DGS10", "FRED", "DGS10", "10-year Treasury yield, %"),
    FreeSeries("FRED:DFF", "FRED", "DFF", "effective fed funds rate, %"),
    FreeSeries("FRED:SOFR", "FRED", "SOFR", "SOFR, % (IG's likely funding benchmark), from 2018"),
    FreeSeries("FRED:BAMLH0A0HYM2", "FRED", "BAMLH0A0HYM2", "US high-yield credit spread, %; FRED keeps only 3 years"),
    FreeSeries("FRED:DTWEXBGS", "FRED", "DTWEXBGS", "broad trade-weighted dollar index, from 2006"),
)


def http_client() -> httpx.Client:
    return httpx.Client(timeout=60.0, follow_redirects=True, verify=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT))


def series_url(series: FreeSeries, since: date | None = None) -> tuple[str, dict]:
    if series.is_cboe:
        return CBOE_URL.format(symbol=series.symbol), {}
    params = {"id": series.symbol}
    if since:
        params["cosd"] = since.isoformat()  # FRED's "observation start date"
    return FRED_URL, params


def series_rows(series: FreeSeries, csv_text: str, raw_id: int | None = None) -> list[dict]:
    reader = csv.DictReader(io.StringIO(csv_text))
    columns = set(reader.fieldnames or [])
    if series.is_cboe:
        date_column, date_format = "DATE", "%m/%d/%Y"
        value_columns = {"open": "OPEN", "high": "HIGH", "low": "LOW", "close": "CLOSE"} if "CLOSE" in columns else {"close": series.symbol}
    else:
        date_column, date_format = "observation_date", "%Y-%m-%d"
        value_columns = {"close": series.symbol}
    missing_columns = ({date_column} | set(value_columns.values())) - columns
    if missing_columns:
        raise ValueError(f"{series.instrument}: file is missing columns {sorted(missing_columns)}; got {reader.fieldnames}")

    rows = []
    for record in reader:
        values = {field: _number(record[column]) for field, column in value_columns.items()}
        if not record[date_column] or values["close"] is None:
            continue  # FRED leaves holidays blank
        rows.append({"instrument": series.instrument, "trading_date": datetime.strptime(record[date_column], date_format).date(), "source": series.source, "open": None, "high": None, "low": None, "close_bid": None, "close_ask": None, "volume": None, "bars_merged": 1, "raw_id": raw_id, **values})
    return rows


def _number(text: str | None) -> float | None:
    text = (text or "").strip()
    if not text or text == ".":
        return None
    return float(text)


def collect_series(connection: Connection, series: FreeSeries, run_id: int | None = None, full_history: bool = False, client: httpx.Client | None = None) -> int:
    since = None if full_history or series.is_cboe else market_db.utc_now().date() - timedelta(days=90)
    url, params = series_url(series, since)
    response = (client or http_client()).get(url, params=params)
    response.raise_for_status()
    raw_id = market_db.save_raw(connection, series.source, url, body=response.text, params=params or None, status_code=response.status_code, run_id=run_id)
    rows = series_rows(series, response.text, raw_id)
    market_db.upsert_daily_bars(connection, rows)
    return len(rows)


def main() -> None:
    from fxdesk.functions.config import Settings

    engine = market_db.make_engine(Settings().market_db_path)
    with engine.begin() as connection:
        run_id = market_db.start_run(connection, "free_series")
    problems = []
    client = http_client()
    for series in FREE_SERIES:
        try:
            with engine.begin() as connection:
                stored = collect_series(connection, series, run_id, full_history=True, client=client)
            with engine.connect() as connection:
                earliest, latest, _ = market_db.bar_date_range(connection, series.instrument, series.source)
            print(f"  {series.instrument:<22} {stored:>6} days  {earliest} to {latest}   {series.description}")
        except Exception as error:  # noqa: BLE001 - one series failing shouldn't stop the others
            message = str(error).splitlines()[0][:200]  # database errors carry the whole statement
            problems.append(f"{series.instrument}: {message}")
            print(f"  {series.instrument:<22} FAILED {message}")
    with engine.begin() as connection:
        market_db.finish_run(connection, run_id, "ok" if not problems else "partial", 0, problems)


if __name__ == "__main__":
    main()
