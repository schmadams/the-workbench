"""Step 3b check: are FX options visible and dealable through the API?

Two modes, both read-only:

    # search a few option-style terms (about 6 requests)
    uv run python -m fxdesk.functions.check_options

    # inspect one option you found on the web platform
    uv run python -m fxdesk.functions.check_options <EPIC>
"""

import sys

from fxdesk.functions.client import IGApiError, IGClient, IGRateLimitError
from fxdesk.functions.config import Settings

SEARCH_TERMS = ("EUR/USD CALL", "EUR/USD option", "Daily EUR/USD")


def search_for_options(client: IGClient) -> None:
    # print everything: IG may label FX options as CURRENCIES, same as spot
    for search_term in SEARCH_TERMS:
        markets = [market for market in client.search_markets(search_term) if market.get("instrumentType") != "SHARES"]
        print(f"'{search_term}': {len(markets)} non-share results")
        for market in markets:
            print(f"    {market['epic']:<36} {market.get('expiry', ''):<10} {market.get('instrumentType', ''):<14} {market.get('instrumentName', '')}")
        print()


def inspect_epic(client: IGClient, epic: str) -> None:
    try:
        market = client.get_market(epic)
    except IGRateLimitError:
        raise
    except IGApiError as error:
        print(f"{epic}: not available via the API ({error.status_code} {error.error_code})")
        return

    instrument = market["instrument"]
    dealing_rules = market["dealingRules"]
    snapshot = market["snapshot"]
    print(f"{epic}: visible via the API")
    print(f"    name={instrument['name']}  type={instrument['type']}  expiry={instrument['expiry']}  status={snapshot['marketStatus']}")
    print(f"    bid={snapshot.get('bid')}  offer={snapshot.get('offer')}  min_size={dealing_rules['minDealSize']['value']}")
    print(f"    marketOrderPreference={dealing_rules.get('marketOrderPreference')}  controlledRiskAllowed={instrument.get('controlledRiskAllowed')}")


def main() -> None:
    settings = Settings()
    if settings.ig_environment != "DEMO":
        raise SystemExit("Set IG_ENVIRONMENT=DEMO in ~/.env for this check")

    client = IGClient(settings)
    try:
        client.login()
        print(f"Active account: {client.current_account_id}\n")
        if len(sys.argv) > 1:
            inspect_epic(client, sys.argv[1])
        else:
            search_for_options(client)
    except IGRateLimitError as error:
        raise SystemExit(f"\nIG rate limit hit ({error.error_code}). Wait 10-15 minutes, then run again once.")


if __name__ == "__main__":
    main()