"""The daily collector: stores the day's US 500 bars, client sentiment, a US 500 option snapshot, the VIX, and the
free Cboe and FRED series (free_series.py). The panel markets are topped up by the weekly panel_backfill instead.

Meant to run once a day shortly before the US cash close (15:45 New York time), while option quotes are live.
Sentiment and option quotes have no history at IG, so every missed day is lost for good; the bars and the VIX can
always be refetched, and a later run overwrites the day's bar with its final close.

Each part is saved on its own, so one failing part (say Cboe is down) doesn't lose the others; the run is recorded in
collector_runs as ok, partial or failed, with what went wrong. A rate-limit error stops the remaining IG parts.
About 20 IG requests, roughly 10 points of the weekly history allowance.

    uv run python -m fxdesk.functions.collector
"""

import json
from datetime import datetime, timedelta

from sqlalchemy import Engine

from fxdesk.functions import market_db
from fxdesk.functions.bar_cleaning import ig_daily_rows
from fxdesk.functions.cboe import VIX_HISTORY_URL, fetch_vix_history_csv, vix_daily_rows
from fxdesk.functions.check_runner import run_demo_check
from fxdesk.functions.client import IGApiError, IGClient, IGRateLimitError
from fxdesk.functions.config import UNIVERSE, US500, Settings
from fxdesk.functions.economic_calendar import collect_calendar
from fxdesk.functions.free_series import FREE_SERIES, collect_series
from fxdesk.functions.models import PriceHistory, SentimentReading
from fxdesk.functions.option_chain import quote_rows_from_search, strikes_around

BAR_LOOKBACK_DAYS = 7  # refetch a week, so a missed run or a late final close is caught up


def bar_window_start(now: datetime) -> datetime:
    """A Saturday at least a week back: starting on a weekend means a Sunday bar is never cut off from its Monday."""
    start = (now - timedelta(days=BAR_LOOKBACK_DAYS)).replace(hour=0, minute=0, second=0, microsecond=0)
    return start - timedelta(days=(start.weekday() - 5) % 7)


class DailyCollection:
    def __init__(self, client: IGClient, engine: Engine):
        self.client = client
        self.engine = engine
        self.problems: list[str] = []
        self.parts_done: list[str] = []
        self.rate_limited = False
        self.run_id: int | None = None
        self.snapshot: dict | None = None  # the US 500's price and status when the run started

    def run(self) -> str:
        with self.engine.begin() as connection:
            self.run_id = market_db.start_run(connection, "daily")

        status = "failed"
        try:
            self._part("US 500 price", self.collect_snapshot)
            self._part("US 500 bars", self.collect_bars)
            self._part("sentiment", self.collect_sentiment)
            self._part("option quotes", self.collect_option_quotes)
            self._part("Cboe VIX", self.collect_vix, needs_ig=False)
            for series in FREE_SERIES:
                self._part(series.instrument, lambda connection, series=series: f"{collect_series(connection, series, self.run_id)} days", needs_ig=False)
            self._part("economic calendar", lambda connection: ", ".join(f"{source} {count}" for source, count in collect_calendar(connection, self.run_id).items()), needs_ig=False)
            status = "ok" if not self.problems else "partial" if self.parts_done else "failed"
        finally:
            with self.engine.begin() as connection:
                market_db.finish_run(connection, self.run_id, status, self.client.request_count, self.problems)
        return status

    def _part(self, name: str, collect, needs_ig: bool = True) -> None:
        if needs_ig and self.rate_limited:
            self.problems.append(f"{name}: skipped after the rate limit")
            return
        try:
            with self.engine.begin() as connection:
                summary = collect(connection)
            self.parts_done.append(name)
            print(f"  {name}: {summary}")
        except IGRateLimitError as error:
            self.rate_limited = True
            self.problems.append(f"{name}: IG rate limit ({error.error_code})")
            print(f"  {name}: IG rate limit, skipping the remaining IG parts")
        except Exception as error:  # noqa: BLE001 - one part failing must not cost the others
            self.problems.append(f"{name}: {error}")
            print(f"  {name}: FAILED {error}")

    def _save_ig_raw(self, connection, endpoint: str, payload, params: dict | None = None) -> int:
        return market_db.save_raw(connection, "IG", endpoint, body=json.dumps(payload), params=params, status_code=200, run_id=self.run_id)

    # --- parts ---------------------------------------------------------

    def collect_snapshot(self, connection) -> str:
        details = self.client.get_market(US500.epic)
        self._save_ig_raw(connection, f"/markets/{US500.epic}", details)
        snapshot = details["snapshot"]
        self.snapshot = {"taken_at": market_db.utc_now(), "bid": snapshot.get("bid"), "offer": snapshot.get("offer"), "status": snapshot.get("marketStatus")}
        return f"bid {self.snapshot['bid']}  offer {self.snapshot['offer']}  {self.snapshot['status']}"

    def collect_bars(self, connection) -> str:
        end = market_db.utc_now()
        start = bar_window_start(end)
        payload = self.client.get_price_history_payload(US500.epic, "DAY", start, end)
        raw_id = self._save_ig_raw(connection, f"/prices/{US500.epic}", payload, params=self.client.price_history_params("DAY", start, end))
        history = PriceHistory.from_ig(US500.epic, "DAY", payload)
        rows = ig_daily_rows(US500.epic, [(bar, raw_id) for bar in history.bars])
        market_db.upsert_daily_bars(connection, rows)
        latest = rows[-1] if rows else None
        return f"{len(rows)} days, latest {latest['trading_date']} close {latest['close']:.2f}" if latest else "no bars returned"

    def collect_sentiment(self, connection) -> str:
        readings = []
        for market in UNIVERSE:
            payload = self.client.get_client_sentiment_payload(market.sentiment_market_id)
            self._save_ig_raw(connection, f"/clientsentiment/{market.sentiment_market_id}", payload)
            reading = SentimentReading.from_ig(payload)
            market_db.save_sentiment(connection, reading.market_id, reading.long_percent, reading.short_percent, run_id=self.run_id)
            readings.append(f"{reading.market_id} {reading.long_percent:.0f}% long")
        return ", ".join(readings)

    def collect_option_quotes(self, connection) -> str:
        if not self.snapshot or self.snapshot["bid"] is None or self.snapshot["offer"] is None:
            raise RuntimeError("no US 500 price to centre the strikes on")
        if self.snapshot["status"] != "TRADEABLE":
            # still stored, but flagged: quotes outside trading hours are indicative
            self.problems.append(f"option quotes: taken while the US 500 was {self.snapshot['status']}")

        spot = (self.snapshot["bid"] + self.snapshot["offer"]) / 2
        strikes = strikes_around(spot)
        rows = []
        for strike in strikes:
            search_term = f"US 500 {strike}"
            results = self.client.search_markets(search_term)
            self._save_ig_raw(connection, "/markets", {"markets": results}, params={"searchTerm": search_term})
            rows += quote_rows_from_search(results, strike)

        # one timestamp for the whole chain: the searches take about a minute, and the US 500 price is from the start
        snapshot_fields = {"run_id": self.run_id, "taken_at": self.snapshot["taken_at"], "underlying_bid": self.snapshot["bid"], "underlying_offer": self.snapshot["offer"]}
        market_db.save_option_quotes(connection, [{**row, **snapshot_fields} for row in rows])
        expiries = sorted({row["expiry"] for row in rows})
        return f"{len(rows)} quotes on {len(strikes)} strikes ({strikes[0]}-{strikes[-1]}), expiries {', '.join(expiries)}"

    def collect_vix(self, connection) -> str:
        csv_text, status_code = fetch_vix_history_csv()
        raw_id = market_db.save_raw(connection, "CBOE", VIX_HISTORY_URL, body=csv_text, status_code=status_code, run_id=self.run_id)
        rows = vix_daily_rows(csv_text, raw_id)
        market_db.upsert_daily_bars(connection, rows)
        return f"latest {rows[-1]['trading_date']} close {rows[-1]['close']:.2f}"


def collect(client: IGClient) -> None:
    engine = market_db.make_engine(Settings().market_db_path)
    collection = DailyCollection(client, engine)
    print("Daily collection")
    status = collection.run()
    print(f"\nRun {collection.run_id}: {status}, {client.request_count} IG requests")
    for problem in collection.problems:
        print(f"  note: {problem}")
    if status == "failed":
        raise SystemExit(1)  # so a scheduler sees the failure


if __name__ == "__main__":
    run_demo_check(collect)
