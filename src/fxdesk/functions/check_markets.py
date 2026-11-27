"""Phase 2 check: confirm the US 500 and VIX epics, their dealing rules, and client sentiment.

Read-only, about 8 requests. Run from the repo root, ideally during US trading hours (weekend quotes are indicative):

    uv run python -m fxdesk.functions.check_markets
"""

from collections import Counter

from fxdesk.functions.check_runner import is_not_found, run_demo_check
from fxdesk.functions.client import IGApiError, IGClient, IGRateLimitError
from fxdesk.functions.config import UNIVERSE, Market


def describe_configured_epic(client: IGClient, market: Market) -> str | None:
    """Prints the market's details and dealing rules; returns its marketId (for sentiment) if the epic exists."""
    try:
        details = client.get_market(market.epic)
    except IGRateLimitError:
        raise
    except IGApiError as error:
        label = "NOT FOUND" if is_not_found(error) else "ERROR"
        print(f"    configured epic {market.epic}: {label} ({error.error_code})")
        return None

    instrument = details["instrument"]
    dealing_rules = details["dealingRules"]
    snapshot = details["snapshot"]
    min_stop = dealing_rules["minNormalStopOrLimitDistance"]
    min_guaranteed_stop = dealing_rules.get("minControlledRiskStopDistance") or {}
    print(f"    configured epic {market.epic}: OK")
    print(f"      name={instrument['name']}  marketId={instrument.get('marketId')}  type={instrument['type']}  expiry={instrument['expiry']}")
    print(f"      status={snapshot['marketStatus']}  bid={snapshot.get('bid')}  offer={snapshot.get('offer')}  spread={_spread(snapshot)}")
    print(f"      min_size={dealing_rules['minDealSize']['value']} {dealing_rules['minDealSize']['unit']}  min_stop={min_stop['value']} {min_stop['unit']}  min_guaranteed_stop={min_guaranteed_stop.get('value')} {min_guaranteed_stop.get('unit', '')}")
    # read-only signs the market can be dealt through the API (the real proof is a demo order, in phase 5)
    print(f"      marketOrderPreference={dealing_rules.get('marketOrderPreference')}  trailingStops={dealing_rules.get('trailingStopsPreference')}  forceOpenAllowed={instrument.get('forceOpenAllowed')}  stopsLimitsAllowed={instrument.get('stopsLimitsAllowed')}")
    print(f"      valueOfOnePip={instrument.get('valueOfOnePip')}  onePipMeans={instrument.get('onePipMeans')}  marginFactor={instrument.get('marginFactor')} {instrument.get('marginFactorUnit', '')}")
    return instrument.get("marketId")


def _spread(snapshot: dict) -> float | None:
    if snapshot.get("bid") is None or snapshot.get("offer") is None:
        return None
    return round(snapshot["offer"] - snapshot["bid"], 4)


def list_search_results(client: IGClient, market: Market) -> None:
    results = client.search_markets(market.search_term)
    type_counts = Counter(result.get("instrumentType", "?") for result in results)
    print(f"    search '{market.search_term}': {len(results)} results by type {dict(type_counts)}")
    for result in results[:15]:
        marker = "<- configured" if result["epic"] == market.epic else ""
        print(f"      {result['epic']:<32} {result.get('expiry', ''):<10} {result.get('instrumentType', ''):<14} {result.get('instrumentName', '')} {marker}")


def show_sentiment(client: IGClient, market_id: str) -> None:
    try:
        reading = client.get_client_sentiment(market_id)
    except IGRateLimitError:
        raise
    except IGApiError as error:
        print(f"    client sentiment for {market_id}: unavailable ({error.error_code})")
        return
    print(f"    client sentiment for {reading.market_id}: {reading.long_percent:.0f}% long / {reading.short_percent:.0f}% short")


def run_checks(client: IGClient) -> None:
    for market in UNIVERSE:
        print(f"{market.name} ({'traded' if market.tradable else 'data only'})")
        market_id = describe_configured_epic(client, market)
        list_search_results(client, market)
        if market_id:
            show_sentiment(client, market_id)
        print()


if __name__ == "__main__":
    run_demo_check(run_checks)
