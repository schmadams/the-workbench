"""Step 3 check: confirm the universe epics and look for FX options on the API.

Read-only, about 15 requests, paced by the client's rate limiter. Run from the repo root:

    uv run python -m fxdesk.functions.check_markets
"""

from collections import Counter

from fxdesk.functions.client import IGApiError, IGClient, IGRateLimitError
from fxdesk.functions.config import UNIVERSE, Settings


def describe_configured_epic(client: IGClient, epic: str) -> None:
    try:
        market = client.get_market(epic)
    except IGRateLimitError:
        raise
    except IGApiError as error:
        label = "NOT FOUND" if error.status_code == 404 or "not-found" in error.error_code else "ERROR"
        print(f"    configured epic {epic}: {label} ({error.error_code})")
        return

    instrument = market["instrument"]
    dealing_rules = market["dealingRules"]
    snapshot = market["snapshot"]
    min_stop = dealing_rules["minNormalStopOrLimitDistance"]
    print(f"    configured epic {epic}: OK")
    print(f"      name={instrument['name']}  type={instrument['type']}  expiry={instrument['expiry']}  status={snapshot['marketStatus']}")
    print(f"      bid={snapshot.get('bid')}  offer={snapshot.get('offer')}  min_size={dealing_rules['minDealSize']['value']}  min_stop={min_stop['value']} {min_stop['unit']}")


def run_checks(client: IGClient) -> None:
    option_markets = []
    for instrument in UNIVERSE:
        readable_pair = f"{instrument.pair[:3]}/{instrument.pair[3:]}"
        print(instrument.pair)
        describe_configured_epic(client, instrument.spot_epic)

        markets = client.search_markets(readable_pair)
        type_counts = Counter(market.get("instrumentType", "?") for market in markets)
        print(f"    search '{readable_pair}': {len(markets)} results by type {dict(type_counts)}\n")
        option_markets += [market for market in markets if "OPT" in market.get("instrumentType", "")]

    # options may not show under the pair name, so also try a direct search
    for search_term in ("FX options", "EUR/USD option"):
        option_markets += [market for market in client.search_markets(search_term) if "OPT" in market.get("instrumentType", "")]

    unique_options = {market["epic"]: market for market in option_markets}
    print(f"Option markets found via API: {len(unique_options)}")
    for market in list(unique_options.values())[:20]:
        print(f"    {market['epic']:<40} {market.get('expiry', ''):<10} {market.get('instrumentType', ''):<16} {market.get('instrumentName', '')}")


def main() -> None:
    settings = Settings()
    if settings.ig_environment != "DEMO":
        raise SystemExit("Set IG_ENVIRONMENT=DEMO in ~/.env for this check")

    client = IGClient(settings)
    try:
        client.login()
        print(f"Active account: {client.current_account_id}\n")
        run_checks(client)
    except IGRateLimitError as error:
        # stop rather than keep hitting IG, which only extends the lockout
        raise SystemExit(f"\nIG rate limit hit ({error.error_code}). Wait 10-15 minutes, then run again once.")


if __name__ == "__main__":
    main()