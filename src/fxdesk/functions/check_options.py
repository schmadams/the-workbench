"""Phase 2 check: are US 500 options visible (and quoted) through the API?

Read-only. Run during US trading hours. Two modes:

    # walk IG's US 500 options branch and list US 500 search results by type (about 5 requests)
    uv run python -m fxdesk.functions.check_options

    # inspect one option epic, from the listing above or the web platform (about 2 requests)
    uv run python -m fxdesk.functions.check_options <EPIC>
"""

import sys
from collections import Counter

from fxdesk.functions.check_runner import is_not_found, run_demo_check
from fxdesk.functions.client import IGApiError, IGClient, IGRateLimitError

# The US 500 options branch of IG's market tree, from a 2023 IG community post
US500_OPTIONS_NODE = "346003"
SEARCH_TERMS = ("US 500", "US 500 option")
MAX_CHILD_NODES = 3  # how many child branches to open, to keep the request count small


def walk_options_branch(client: IGClient) -> None:
    try:
        branch = client.get_market_navigation(US500_OPTIONS_NODE)
    except IGRateLimitError:
        raise
    except IGApiError as error:
        # the navigation endpoint returned 404 for every FX node tried in October
        print(f"Node {US500_OPTIONS_NODE}: {'NOT FOUND' if is_not_found(error) else 'ERROR'} ({error.status_code} {error.error_code})\n")
        return

    child_nodes = branch.get("nodes") or []
    markets = branch.get("markets") or []
    print(f"Node {US500_OPTIONS_NODE}: {len(child_nodes)} child nodes, {len(markets)} markets")
    for node in child_nodes:
        print(f"    node {node['id']:<10} {node['name']}")
    _print_markets(markets)

    for node in child_nodes[:MAX_CHILD_NODES]:
        child_branch = client.get_market_navigation(node["id"])
        print(f"\n  {node['name']} ({node['id']}): {len(child_branch.get('nodes') or [])} child nodes, {len(child_branch.get('markets') or [])} markets")
        _print_markets(child_branch.get("markets") or [], indent="    ")
    print()


def _print_markets(markets: list[dict], indent: str = "  ", limit: int = 12) -> None:
    for market in markets[:limit]:
        print(f"{indent}{market['epic']:<36} {market.get('expiry', ''):<10} {market.get('instrumentType', ''):<16} bid={market.get('bid')} offer={market.get('offer')}  {market.get('instrumentName', '')}")
    if len(markets) > limit:
        print(f"{indent}... and {len(markets) - limit} more")


def search_by_type(client: IGClient) -> None:
    for search_term in SEARCH_TERMS:
        results = client.search_markets(search_term)
        type_counts = Counter(result.get("instrumentType", "?") for result in results)
        print(f"'{search_term}': {len(results)} results by type {dict(type_counts)}")
        option_like = [result for result in results if "OPT" in result.get("instrumentType", "") or "CALL" in result.get("instrumentName", "").upper() or "PUT" in result.get("instrumentName", "").upper()]
        _print_markets(option_like or results, indent="    ")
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
    print(f"    bid={snapshot.get('bid')}  offer={snapshot.get('offer')}  min_size={dealing_rules['minDealSize']['value']} {dealing_rules['minDealSize']['unit']}")
    print(f"    marketOrderPreference={dealing_rules.get('marketOrderPreference')}  stopsLimitsAllowed={instrument.get('stopsLimitsAllowed')}  expiryDetails={instrument.get('expiryDetails')}")


def run_checks(client: IGClient) -> None:
    if len(sys.argv) > 1:
        inspect_epic(client, sys.argv[1])
        return
    walk_options_branch(client)
    search_by_type(client)


if __name__ == "__main__":
    run_demo_check(run_checks)
