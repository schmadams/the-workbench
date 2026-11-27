"""/analysis: price, volatility and its forecast, the option smile, sentiment and data status (from market.db)."""

from typing import Literal

from fastapi import APIRouter, Query

from backend.services import analysis

router = APIRouter(prefix="/analysis", tags=["analysis"])

Period = Literal["6M", "1Y", "3Y", "5Y", "ALL"]


@router.get("/price")
def price(period: Period = "1Y"):
    return analysis.price(period)


@router.get("/volatility")
def volatility(period: Period = "1Y"):
    return analysis.volatility(period)


@router.get("/options")
def options(expiry: str | None = Query(None, max_length=12)):
    return analysis.options(expiry)


@router.get("/sentiment")
def sentiment():
    return analysis.sentiment()


@router.get("/data-status")
def data_status():
    return analysis.data_status()
