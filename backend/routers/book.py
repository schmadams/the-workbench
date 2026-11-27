"""/book: the account, open positions, PnL and trade history (from IG until the ledger exists)."""

from fastapi import APIRouter, HTTPException, Query

from fxdesk.functions.client import IGApiError

from backend.services import book

router = APIRouter(prefix="/book", tags=["book"])


def _from_ig(fetch):
    try:
        return fetch()
    except IGApiError as error:
        # 503 with IG's own error code, which the website shows as a message instead of a broken page
        raise HTTPException(status_code=503, detail=f"IG: {error.error_code}") from error


@router.get("/account")
def account():
    return _from_ig(book.account)


@router.get("/positions")
def positions():
    return _from_ig(book.positions)


@router.get("/pnl")
def pnl(days: int = Query(365, ge=1, le=3650)):
    return _from_ig(lambda: book.pnl_series(days))


@router.get("/trades")
def trades(days: int = Query(365, ge=1, le=3650)):
    return _from_ig(lambda: book.trade_history(days))
