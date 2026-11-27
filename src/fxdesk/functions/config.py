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

    # Ledger: local SQLite for now, Supabase Postgres later
    database_url: str = "sqlite:///fxdesk_demo.db"

    # Pushover
    pushover_app_token: SecretStr = SecretStr("")
    pushover_user_key: SecretStr = SecretStr("")

    # Live trading needs this as well as IG_ENVIRONMENT=LIVE
    allow_live_trading: bool = False

    @property
    def ig_base_url(self) -> str:
        return IG_BASE_URLS[self.ig_environment]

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
class Instrument:
    pair: str
    spot_epic: str
    expiry: str = "DFB"  # daily funded bet
    currency_code: str = "GBP"


# Epics follow IG's usual spread bet pattern; confirmed against demo in step 3
UNIVERSE: tuple[Instrument, ...] = (
    Instrument("EURUSD", "CS.D.EURUSD.TODAY.IP"),
    Instrument("GBPUSD", "CS.D.GBPUSD.TODAY.IP"),
    Instrument("USDJPY", "CS.D.USDJPY.TODAY.IP"),
    Instrument("AUDUSD", "CS.D.AUDUSD.TODAY.IP"),
    Instrument("USDCAD", "CS.D.USDCAD.TODAY.IP"),
    Instrument("USDCHF", "CS.D.USDCHF.TODAY.IP"),
)

INSTRUMENTS_BY_EPIC = {instrument.spot_epic: instrument for instrument in UNIVERSE}