"""Phase 2 check: current prices for the universe and open positions with unrealised PnL.

Read-only, about 4 requests. Run from the repo root during trading hours:

    uv run python -m fxdesk.functions.check_book
"""

from fxdesk.functions.check_runner import is_not_found, run_demo_check
from fxdesk.functions.client import IGApiError, IGClient, IGRateLimitError
from fxdesk.functions.config import UNIVERSE


def show_prices(client: IGClient) -> None:
    print("Prices")
    for market in UNIVERSE:
        try:
            snapshot = client.get_market(market.epic)["snapshot"]
        except IGRateLimitError:
            raise
        except IGApiError as error:
            print(f"    {market.name:<18} {market.epic}: {'NOT FOUND' if is_not_found(error) else error.error_code}")
            continue
        print(f"    {market.name:<18} bid={snapshot.get('bid')}  offer={snapshot.get('offer')}  status={snapshot['marketStatus']}  updated={snapshot.get('updateTime')}")
    print()


def show_positions(client: IGClient) -> None:
    positions = client.get_positions()
    print(f"Open positions: {len(positions)}")
    total_pnl = 0.0
    for position in positions:
        pnl = position.unrealised_pnl
        total_pnl += pnl or 0.0
        pnl_text = f"£{pnl:,.2f}" if pnl is not None else "n/a"
        print(f"    {position.instrument_name:<22} {position.direction:<4} £{position.size}/pt  open={position.open_level}  close_side={position.close_level}  stop={position.stop_level}  pnl={pnl_text}")
    if positions:
        print(f"    total unrealised PnL: £{total_pnl:,.2f}")


def run_checks(client: IGClient) -> None:
    show_prices(client)
    show_positions(client)


if __name__ == "__main__":
    run_demo_check(run_checks)
