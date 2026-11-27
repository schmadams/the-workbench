"""Settings and trading universe.

Secrets come from environment variables or a .env file, never from code.
"""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

IG_BASE_URLS = {
    "DEMO": "https://demo-api.ig.com/gateway/deal",
    "LIVE": "https://api.ig.com/gateway/deal",
}

# .env location: FXDESK_ENV_FILE if set, otherwise ~/.env; a repo .env, if present, overrides it
ENV_FILES = (os.environ.get("FXDESK_ENV_FILE", str(Path.home() / ".env")), ".env")

# <repo>/data, wherever the command is run from (this file is <repo>/src/fxdesk/functions/config.py)
REPO_DATA_DIR = Path(__file__).resolve().parents[3] / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILES, env_file_encoding="utf-8", extra="ignore")

    # IG
    ig_environment: Literal["DEMO", "LIVE"] = "DEMO"

    # one set of credentials per environment; the active set follows IG_ENVIRONMENT
    ig_username_demo: str = ""
    ig_password_demo: SecretStr = SecretStr("")
    ig_api_key_demo: SecretStr = Field(default=SecretStr(""), validation_alias=AliasChoices("IG_API_KEY_DEMO", "ig_api_fx1_demo"))
    ig_account_id_demo: str = ""

    ig_username_live: str = ""
    ig_password_live: SecretStr = SecretStr("")
    ig_api_key_live: SecretStr = Field(default=SecretStr(""), validation_alias=AliasChoices("IG_API_KEY_LIVE", "ig_api_fx1"))
    ig_account_id_live: str = ""

    # SQLite files live here: the repo's data/ folder locally, the volume's mount path on Railway (DATA_DIR)
    data_dir: Path = REPO_DATA_DIR

    # FRED (free key, fred.stlouisfed.org): release dates for the economic calendar
    fred_api_key: SecretStr = SecretStr("")

    # Pushover
    pushover_app_token: SecretStr = SecretStr("")
    pushover_user_key: SecretStr = SecretStr("")

    # Live trading needs this as well as IG_ENVIRONMENT=LIVE
    allow_live_trading: bool = False

    @property
    def ig_base_url(self) -> str:
        return IG_BASE_URLS[self.ig_environment]

    # market data is the same whichever account reads it; each environment keeps its own ledger
    @property
    def market_db_path(self) -> Path:
        return self.data_dir / "market.db"

    @property
    def ledger_db_path(self) -> Path:
        return self.data_dir / f"ledger_{self.ig_environment.lower()}.db"

    # active credentials always match the environment, so live details can't reach the demo API or vice versa
    @property
    def is_demo(self) -> bool:
        return self.ig_environment == "DEMO"

    @property
    def ig_username(self) -> str:
        return self.ig_username_demo if self.is_demo else self.ig_username_live

    @property
    def ig_password(self) -> SecretStr:
        return self.ig_password_demo if self.is_demo else self.ig_password_live

    @property
    def ig_api_key(self) -> SecretStr:
        return self.ig_api_key_demo if self.is_demo else self.ig_api_key_live

    @property
    def ig_account_id(self) -> str:
        return self.ig_account_id_demo if self.is_demo else self.ig_account_id_live

    def assert_safe_to_trade(self) -> None:
        if self.ig_environment == "LIVE" and not self.allow_live_trading:
            raise RuntimeError("LIVE environment selected but ALLOW_LIVE_TRADING is not set")


@dataclass(frozen=True)
class Market:
    name: str
    epic: str
    search_term: str  # what check_markets searches IG for to confirm the epic
    sentiment_market_id: str  # IG's marketId, which the client sentiment endpoint takes instead of the epic
    tradable: bool  # False: read for data only, never dealt
    expiry: str = "DFB"  # daily funded bet
    currency_code: str = "GBP"


# Both confirmed on demo 27 Nov 2026 (check_markets). US 500: min £0.04/pt, min stop 1 pt, 0.5-0.7 pt spread.
# VIX: the market exists, but demo returns no quotes and refuses its price history (unauthorised.access.to.equity.exception)
US500 = Market("US 500", "IX.D.SPTRD.DAILY.IP", search_term="US 500", sentiment_market_id="US500", tradable=True)
VIX = Market("Volatility Index", "CC.D.VIX.USS.IP", search_term="Volatility Index", sentiment_market_id="VOLIN", tradable=False)

UNIVERSE: tuple[Market, ...] = (US500, VIX)

MARKETS_BY_EPIC = {market.epic: market for market in UNIVERSE}