"""The backend's one connection to market.db (read here, written only by the collector and backfills)."""

from functools import cache

from sqlalchemy import Engine

from fxdesk.functions import market_db
from fxdesk.functions.config import Settings


@cache
def settings() -> Settings:
    return Settings()


@cache
def market_engine() -> Engine:
    return market_db.make_engine(settings().market_db_path)
