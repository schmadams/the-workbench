"""The VIX's daily history from Cboe's free CSV, used because IG's demo account won't serve VIX prices.

One file holds every day since 1990 (DATE,OPEN,HIGH,LOW,CLOSE, dates as MM/DD/YYYY), so each pull is the whole history
and the store simply upserts it. Index levels only: there's no bid or ask.
"""

import csv
import io
import ssl
from datetime import datetime

import httpx
import truststore

VIX_HISTORY_URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
VIX_INSTRUMENT = "CBOE:VIX"
SOURCE_CBOE = "CBOE"


def fetch_vix_history_csv(http_client: httpx.Client | None = None) -> tuple[str, int]:
    """Returns (csv text, status code); Cboe redirects the cdn address, so redirects are followed."""
    client = http_client or httpx.Client(timeout=60.0, follow_redirects=True, verify=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT))
    response = client.get(VIX_HISTORY_URL)
    response.raise_for_status()
    return response.text, response.status_code


def vix_daily_rows(csv_text: str, raw_id: int | None = None) -> list[dict]:
    reader = csv.DictReader(io.StringIO(csv_text))
    missing_columns = {"DATE", "OPEN", "HIGH", "LOW", "CLOSE"} - set(reader.fieldnames or [])
    if missing_columns:
        # a changed file format should stop the run, not quietly store nonsense
        raise ValueError(f"Cboe VIX file is missing columns {sorted(missing_columns)}; got {reader.fieldnames}")

    rows = []
    for record in reader:
        if not record["DATE"]:
            continue
        rows.append(
            {
                "instrument": VIX_INSTRUMENT,
                "trading_date": datetime.strptime(record["DATE"], "%m/%d/%Y").date(),
                "source": SOURCE_CBOE,
                "open": _number(record["OPEN"]),
                "high": _number(record["HIGH"]),
                "low": _number(record["LOW"]),
                "close": _number(record["CLOSE"]),
                "close_bid": None,
                "close_ask": None,
                "volume": None,
                "bars_merged": 1,
                "raw_id": raw_id,
            }
        )
    return rows


def _number(text: str) -> float | None:
    return float(text) if text and text.strip() else None
