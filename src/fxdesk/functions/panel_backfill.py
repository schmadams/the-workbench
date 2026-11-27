"""Phase A backfill: ten years of daily bars for every panel market, a slice at a time inside IG's weekly allowance.

IG allows about 10,000 history points a week and each market needs about 3,100, so the panel takes several weeks.
Each run picks up where the last stopped, from what's already in market.db:

  1. top up every market that has bars, from a week before its latest bar to now (a few points each)
  2. extend history backwards a year at a time, in panel priority order, until ten years are in or IG has no more
  3. stop when the allowance left would dip below the reserve kept for the daily collector (each run first reads the
     allowance with a one-day request, so even its first slice respects the reserve)

Year slices start and end on Saturdays, so a Sunday evening bar is never split from its Monday (bar_cleaning.py).
Read-only against IG. Run it once a week until it reports the panel complete:

    uv run python -m fxdesk.functions.panel_backfill
"""

import json
from datetime import date, datetime, timedelta

from sqlalchemy import Engine

from fxdesk.functions import market_db
from fxdesk.functions.bar_cleaning import SOURCE_IG, ig_daily_rows
from fxdesk.functions.check_runner import run_demo_check
from fxdesk.functions.client import IGApiError, IGClient, IGRateLimitError
from fxdesk.functions.config import Settings
from fxdesk.functions.models import PriceHistory
from fxdesk.functions.panel import PANEL, PanelMarket

YEARS_OF_HISTORY = 10
SLICE_DAYS = 364  # 52 weeks, so a slice that starts on a Saturday ends on one
SLICE_COST = 330  # history points a year of daily bars uses (about 312, with margin)
ALLOWANCE_RESERVE = 1000  # left untouched for the daily collector
CLOSE_ENOUGH_DAYS = 14  # complete once within two weeks of the ten-year start (52-week slices fall ~12 days short of 10 years)


class AllowanceLow(Exception):
    """The weekly history allowance is down to the reserve: stop for this week."""


def saturday_on_or_before(day: date) -> datetime:
    return datetime.combine(day - timedelta(days=(day.weekday() - 5) % 7), datetime.min.time())


class PanelBackfill:
    def __init__(self, client: IGClient, engine: Engine, markets: tuple[PanelMarket, ...] = PANEL, today: date | None = None):
        self.client = client
        self.engine = engine
        self.markets = markets
        self.today = today or market_db.utc_now().date()
        self.history_start = self.today.replace(year=self.today.year - YEARS_OF_HISTORY)
        self.remaining_allowance: int | None = None
        self.points_used = 0
        self.problems: list[str] = []
        self.run_id: int | None = None

    def run(self) -> str:
        with self.engine.begin() as connection:
            self.run_id = market_db.start_run(connection, "panel_backfill")
        status = "failed"
        try:
            self._probe_allowance()
            for market in self.markets:
                self._top_up(market)
            for market in self.markets:
                self._extend_backwards(market)
            status = "ok" if not self.problems else "partial"
        except AllowanceLow:
            status = "partial"
            self.problems.append(f"allowance down to {self.remaining_allowance}; stopped for this week")
        except IGRateLimitError as error:
            status = "partial"
            self.problems.append(f"IG rate limit ({error.error_code})")
        finally:
            with self.engine.begin() as connection:
                market_db.finish_run(connection, self.run_id, status, self.client.request_count, self.problems)
        return status

    # --- steps ---------------------------------------------------------

    def _probe_allowance(self) -> None:
        # IG only reports the allowance on a history reply, so ask for a single day (at most one point) before any real pull
        end = market_db.utc_now()
        history = self.client.get_price_history(self.markets[0].epic, "DAY", end - timedelta(days=1), end)
        self.remaining_allowance = history.remaining_allowance
        self.points_used += len(history.bars)
        print(f"  allowance left at start: {self.remaining_allowance}")

    def _top_up(self, market: PanelMarket) -> None:
        with self.engine.connect() as connection:
            _, latest, _ = market_db.bar_date_range(connection, market.epic, SOURCE_IG)
        if latest is None or latest >= self.today:
            return
        self._pull(market, saturday_on_or_before(latest - timedelta(days=7)), market_db.utc_now())

    def _extend_backwards(self, market: PanelMarket) -> None:
        previous_earliest = None
        while True:
            with self.engine.connect() as connection:
                earliest, _, _ = market_db.bar_date_range(connection, market.epic, SOURCE_IG)
                exhausted_before = market_db.history_exhausted_before(connection, market.epic)
            if exhausted_before is not None or (earliest is not None and earliest <= self.history_start + timedelta(days=CLOSE_ENOUGH_DAYS)):
                return
            if earliest is not None and earliest == previous_earliest:
                # the last slice added nothing older: treat that as the start of IG's history rather than ask again
                with self.engine.begin() as connection:
                    market_db.mark_history_exhausted(connection, market.epic, earliest)
                self.problems.append(f"{market.name}: no history before {earliest}")
                return
            previous_earliest = earliest

            # end on the Saturday before the earliest stored day, so its Monday's Sunday bar isn't pulled on its own
            slice_end = saturday_on_or_before(earliest) if earliest else market_db.utc_now()
            slice_start = max(saturday_on_or_before((slice_end - timedelta(days=SLICE_DAYS)).date()), saturday_on_or_before(self.history_start))
            bars_stored = self._pull(market, slice_start, slice_end)
            if bars_stored == 0:
                with self.engine.begin() as connection:
                    market_db.mark_history_exhausted(connection, market.epic, slice_end.date())
                self.problems.append(f"{market.name}: IG history starts after {slice_end:%Y-%m-%d}")
                return

    def _pull(self, market: PanelMarket, start: datetime, end: datetime) -> int:
        if self.remaining_allowance is not None and self.remaining_allowance < ALLOWANCE_RESERVE + SLICE_COST:
            raise AllowanceLow()
        try:
            payload = self.client.get_price_history_payload(market.epic, "DAY", start, end)
        except IGRateLimitError:
            raise
        except IGApiError as error:
            self.problems.append(f"{market.name} {start:%Y-%m-%d} to {end:%Y-%m-%d}: {error.error_code}")
            return 0

        history = PriceHistory.from_ig(market.epic, "DAY", payload)
        if history.remaining_allowance is not None:
            self.remaining_allowance = history.remaining_allowance
        self.points_used += len(history.bars)
        with self.engine.begin() as connection:
            raw_id = market_db.save_raw(connection, "IG", f"/prices/{market.epic}", body=json.dumps(payload), params=self.client.price_history_params("DAY", start, end), status_code=200, run_id=self.run_id)
            rows = ig_daily_rows(market.epic, [(bar, raw_id) for bar in history.bars])
            market_db.upsert_daily_bars(connection, rows)
        print(f"  {market.name:<16} {start:%Y-%m-%d} to {end:%Y-%m-%d}: {len(rows):>4} days   allowance left {self.remaining_allowance}")
        return len(rows)

    # --- report --------------------------------------------------------

    def progress(self) -> list[dict]:
        return panel_progress(self.engine, self.markets, self.today)


def panel_progress(engine: Engine, markets: tuple[PanelMarket, ...] = PANEL, today: date | None = None) -> list[dict]:
    """Per market: earliest and latest stored day, number of days, and whether its ten years are in."""
    today = today or market_db.utc_now().date()
    history_start = today.replace(year=today.year - YEARS_OF_HISTORY)
    rows = []
    with engine.connect() as connection:
        for market in markets:
            earliest, latest, days = market_db.bar_date_range(connection, market.epic, SOURCE_IG)
            exhausted_before = market_db.history_exhausted_before(connection, market.epic)
            complete = exhausted_before is not None or (earliest is not None and earliest <= history_start + timedelta(days=CLOSE_ENOUGH_DAYS))
            rows.append({"market": market.name, "asset_class": market.asset_class, "earliest": earliest, "latest": latest, "days": days, "complete": complete})
    return rows


def backfill_panel(client: IGClient) -> None:
    engine = market_db.make_engine(Settings().market_db_path)
    backfill = PanelBackfill(client, engine)
    print(f"Panel backfill to {backfill.history_start}")
    status = backfill.run()

    progress = backfill.progress()
    print(f"\nRun {backfill.run_id}: {status}, {client.request_count} IG requests, {backfill.points_used} history points, allowance left {backfill.remaining_allowance}")
    for problem in backfill.problems:
        print(f"  note: {problem}")
    print()
    for row in progress:
        span = f"{row['earliest']} to {row['latest']}" if row["earliest"] else "-"
        print(f"  {row['market']:<16} {row['days']:>5} days  {span:<26} {'complete' if row['complete'] else ''}")
    remaining_markets = sum(1 for row in progress if not row["complete"])
    if remaining_markets:
        weeks_left = remaining_markets * YEARS_OF_HISTORY * SLICE_COST / (10_000 - ALLOWANCE_RESERVE)
        print(f"\n{remaining_markets} markets still to fill: about {weeks_left:.0f} more weekly runs")
    else:
        print("\nPanel complete.")


if __name__ == "__main__":
    run_demo_check(backfill_panel)
