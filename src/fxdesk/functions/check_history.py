"""Phase 2 check: pull a few weeks of daily bars for the US 500 and VIX, to see the response format before the backfill.

Read-only, about 3 requests, and uses roughly 40 points of IG's weekly historical-data allowance (about 10,000).

    uv run python -m fxdesk.functions.check_history
"""

from datetime import UTC, datetime, timedelta

from fxdesk.functions.check_runner import is_not_found, run_demo_check
from fxdesk.functions.client import IGApiError, IGClient, IGRateLimitError
from fxdesk.functions.config import UNIVERSE

LOOKBACK_DAYS = 28


def show_history(client: IGClient) -> None:
    end = datetime.now(UTC).replace(tzinfo=None)
    start = end - timedelta(days=LOOKBACK_DAYS)
    for market in UNIVERSE:
        try:
            history = client.get_price_history(market.epic, "DAY", start, end)
        except IGRateLimitError:
            raise
        except IGApiError as error:
            print(f"{market.name} {market.epic}: {'NOT FOUND' if is_not_found(error) else error.error_code}\n")
            continue

        print(f"{market.name} {market.epic}: {len(history.bars)} daily bars")
        print(f"    {'date (UTC)':<20} {'open bid':>10} {'high bid':>10} {'low bid':>10} {'close bid':>10} {'close ask':>10} {'spread':>7}")
        for bar in history.bars:
            spread = f"{bar.close_spread:.2f}" if bar.close_spread is not None else "-"
            print(f"    {bar.time_utc:%Y-%m-%d %H:%M}     {bar.open_bid!s:>10} {bar.high_bid!s:>10} {bar.low_bid!s:>10} {bar.close_bid!s:>10} {bar.close_ask!s:>10} {spread:>7}")
        print(f"    remaining weekly allowance: {history.remaining_allowance} points, resets in {_hours(history.allowance_expiry_seconds)}\n")


def _hours(seconds: int | None) -> str:
    return f"{seconds / 3600:.1f} h" if seconds is not None else "?"


if __name__ == "__main__":
    run_demo_check(show_history)
