"""One-off backfill: about 10 years of US 500 daily bars from IG, and the VIX's full daily history from Cboe.

IG is pulled a year at a time, newest first, so if history runs out or the weekly allowance gets low, the recent years
are already in. Every reply goes into raw_responses untouched; the bars are cleaned together at the end (so a Sunday
bar at a chunk edge still finds its Monday) and upserted, so running it again is safe.

Read-only against IG, about 12 requests and roughly 3,100 of the ~10,000 weekly history points.

    uv run python -m fxdesk.functions.backfill
"""

import json
from datetime import timedelta

from fxdesk.functions import market_db
from fxdesk.functions.bar_cleaning import SOURCE_IG, ig_daily_rows
from fxdesk.functions.cboe import VIX_HISTORY_URL, VIX_INSTRUMENT, fetch_vix_history_csv, vix_daily_rows
from fxdesk.functions.check_runner import run_demo_check
from fxdesk.functions.client import IGApiError, IGClient, IGRateLimitError
from fxdesk.functions.config import US500, Settings
from fxdesk.functions.models import PriceHistory

YEARS_BACK = 10
ALLOWANCE_RESERVE = 1000  # leave this much of the weekly allowance for the daily collector


def backfill_ig(client: IGClient, connection, run_id: int, problems: list[str]) -> int:
    end = market_db.utc_now()
    bars_with_raw_ids = []
    for years_ago in range(YEARS_BACK):
        chunk_end = end - timedelta(days=365 * years_ago)
        chunk_start = chunk_end - timedelta(days=365)
        params = client.price_history_params("DAY", chunk_start, chunk_end)
        try:
            payload = client.get_price_history_payload(US500.epic, "DAY", chunk_start, chunk_end)
        except IGRateLimitError:
            raise
        except IGApiError as error:
            problems.append(f"IG {chunk_start:%Y-%m-%d} to {chunk_end:%Y-%m-%d}: {error.error_code}")
            print(f"  {chunk_start:%Y-%m-%d} to {chunk_end:%Y-%m-%d}: {error.error_code}, stopping")
            break

        raw_id = market_db.save_raw(connection, "IG", f"/prices/{US500.epic}", body=json.dumps(payload), params=params, status_code=200, run_id=run_id)
        history = PriceHistory.from_ig(US500.epic, "DAY", payload)
        bars_with_raw_ids += [(bar, raw_id) for bar in history.bars]
        print(f"  {chunk_start:%Y-%m-%d} to {chunk_end:%Y-%m-%d}: {len(history.bars):>4} bars   allowance left {history.remaining_allowance}")

        if not history.bars:
            problems.append(f"IG history ends before {chunk_end:%Y-%m-%d}")
            break
        if history.remaining_allowance is not None and history.remaining_allowance < ALLOWANCE_RESERVE + 400:
            problems.append(f"Stopped at {chunk_start:%Y-%m-%d} to keep {ALLOWANCE_RESERVE} allowance points in reserve")
            break

    rows = ig_daily_rows(US500.epic, bars_with_raw_ids)
    market_db.upsert_daily_bars(connection, rows)
    merged_days = sum(1 for row in rows if row["bars_merged"] > 1)
    if rows:
        print(f"  US 500: {len(rows)} trading days from {rows[0]['trading_date']} to {rows[-1]['trading_date']} ({merged_days} with a Sunday bar folded in)")
    return len(rows)


def backfill_cboe_vix(connection, run_id: int, problems: list[str]) -> int:
    try:
        csv_text, status_code = fetch_vix_history_csv()
    except Exception as error:  # noqa: BLE001 - a Cboe failure is recorded, and the IG part still counts
        problems.append(f"Cboe VIX: {error}")
        print(f"  Cboe VIX failed: {error}")
        return 0
    raw_id = market_db.save_raw(connection, "CBOE", VIX_HISTORY_URL, body=csv_text, status_code=status_code, run_id=run_id)
    rows = vix_daily_rows(csv_text, raw_id)
    market_db.upsert_daily_bars(connection, rows)
    print(f"  VIX: {len(rows)} days from {rows[0]['trading_date']} to {rows[-1]['trading_date']}")
    return len(rows)


def run_backfill(client: IGClient) -> None:
    engine = market_db.make_engine(Settings().market_db_path)
    problems: list[str] = []

    # the run row is committed first, so a crash still leaves a record of the attempt
    with engine.begin() as connection:
        run_id = market_db.start_run(connection, "backfill")

    status = "failed"
    try:
        # each source commits on its own, so a Cboe failure doesn't throw away the IG pull
        print("US 500 from IG")
        with engine.begin() as connection:
            ig_days = backfill_ig(client, connection, run_id, problems)
        print("\nVIX from Cboe")
        with engine.begin() as connection:
            vix_days = backfill_cboe_vix(connection, run_id, problems)
        status = "ok" if ig_days and vix_days and not problems else "partial" if ig_days or vix_days else "failed"
    finally:
        with engine.begin() as connection:
            market_db.finish_run(connection, run_id, status, client.request_count, problems)
        with engine.connect() as connection:
            print(f"\nRun {run_id}: {status}, {client.request_count} IG requests")
            print(f"  latest US 500 day {market_db.latest_bar_date(connection, US500.epic, SOURCE_IG)}, latest VIX day {market_db.latest_bar_date(connection, VIX_INSTRUMENT, 'CBOE')}")
        for problem in problems:
            print(f"  note: {problem}")


if __name__ == "__main__":
    run_demo_check(run_backfill)
