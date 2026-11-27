"""Shared start and stop for the read-only check scripts: demo only, one login, a clean exit on a rate limit."""

from collections.abc import Callable

from fxdesk.functions.client import IGApiError, IGClient, IGRateLimitError
from fxdesk.functions.config import Settings


def run_demo_check(check: Callable[[IGClient], None]) -> None:
    settings = Settings()
    if settings.ig_environment != "DEMO":
        raise SystemExit("Set IG_ENVIRONMENT=DEMO in ~/.env for this check")

    client = IGClient(settings)
    try:
        client.login()
        print(f"Active account: {client.current_account_id}\n")
        check(client)
    except IGRateLimitError as error:
        # stop rather than keep hitting IG, which only extends the lockout
        raise SystemExit(f"\nIG rate limit hit ({error.error_code}). Wait 10-15 minutes, then run again once.")
    except IGApiError as error:
        raise SystemExit(f"\nIG error: {error}")


def is_not_found(error: IGApiError) -> bool:
    return error.status_code == 404 or "not-found" in error.error_code or "invalid" in error.error_code
