"""IG REST client: session handling, rate limiting and read calls.

Uses v2 sessions (CST + X-SECURITY-TOKEN headers), which last hours rather
than the one-minute v3 tokens. IG can hand out new tokens on any response
(an account switch always does), so tokens are refreshed from every reply.
"""

import httpx

from fxdesk.functions.config import Settings
from fxdesk.functions.rate_limit import IGRateLimits

RATE_LIMIT_ERROR_CODES = {
    "error.public-api.exceeded-api-key-allowance",
    "error.public-api.exceeded-account-allowance",
    "error.public-api.exceeded-account-trading-allowance",
    "error.public-api.exceeded-account-historical-data-allowance",
}


class IGApiError(Exception):
    def __init__(self, status_code: int, error_code: str, path: str):
        super().__init__(f"IG API {status_code} on {path}: {error_code}")
        self.status_code = status_code
        self.error_code = error_code
        self.path = path


class IGRateLimitError(IGApiError):
    """IG refused the request because an allowance is used up; wait, don't retry."""


class IGClient:
    def __init__(self, settings: Settings, http_client: httpx.Client | None = None, rate_limits: IGRateLimits | None = None):
        self.settings = settings
        self.http = http_client or httpx.Client(base_url=settings.ig_base_url, timeout=30.0)
        self.rate_limits = rate_limits or IGRateLimits()
        self.session_headers: dict[str, str] = {}
        self.current_account_id: str | None = None

    # --- session -------------------------------------------------------

    def login(self, attempt: int = 1) -> None:
        self.session_headers = {}
        self.rate_limits.non_trading.acquire()
        response = self.http.post(
            "/session",
            headers=self._base_headers(version="2"),
            json={"identifier": self.settings.ig_username, "password": self.settings.ig_password.get_secret_value()},
        )
        self._raise_for_error(response, "/session")
        self._update_tokens(response)
        self.current_account_id = response.json().get("currentAccountId")

        # switch to the configured account if IG logged us into a different one
        wanted_account_id = self.settings.ig_account_id
        if wanted_account_id and self.current_account_id != wanted_account_id:
            try:
                self._request("PUT", "/session", version="1", json={"accountId": wanted_account_id, "defaultAccount": False}, retry_auth=False)
            except IGApiError as error:
                # IG occasionally rejects a fresh token on the switch; start a new session once
                if error.status_code == 401 and attempt == 1:
                    return self.login(attempt=2)
                raise
            self.current_account_id = wanted_account_id

    # --- reads ---------------------------------------------------------

    def get_accounts(self) -> list[dict]:
        payload = self._request("GET", "/accounts", version="1")
        return payload.get("accounts", [])

    def search_markets(self, search_term: str) -> list[dict]:
        payload = self._request("GET", "/markets", version="1", params={"searchTerm": search_term})
        return payload.get("markets", [])

    def get_market(self, epic: str) -> dict:
        # instrument details, dealing rules (min size, stop distances) and a price snapshot
        return self._request("GET", f"/markets/{epic}", version="3")

    # --- plumbing ------------------------------------------------------

    def _base_headers(self, version: str) -> dict[str, str]:
        return {
            "X-IG-API-KEY": self.settings.ig_api_key.get_secret_value(),
            "Version": version,
            "Accept": "application/json; charset=UTF-8",
            "Content-Type": "application/json; charset=UTF-8",
        }

    def _update_tokens(self, response: httpx.Response) -> None:
        for header_name in ("CST", "X-SECURITY-TOKEN"):
            if response.headers.get(header_name):
                self.session_headers[header_name] = response.headers[header_name]

    def _request(self, method: str, path: str, version: str, json: dict | None = None, params: dict | None = None, trading: bool = False, retry_auth: bool = True) -> dict:
        if not self.session_headers:
            self.login()

        limiter = self.rate_limits.trading if trading else self.rate_limits.non_trading
        limiter.acquire()

        headers = {**self._base_headers(version), **self.session_headers}
        response = self.http.request(method, path, headers=headers, json=json, params=params)
        self._update_tokens(response)

        if response.status_code == 401 and retry_auth:
            # session expired: log in again and retry once
            self.session_headers = {}
            self.login()
            return self._request(method, path, version, json=json, params=params, trading=trading, retry_auth=False)

        self._raise_for_error(response, path)
        return response.json() if response.content else {}

    @staticmethod
    def _raise_for_error(response: httpx.Response, path: str) -> None:
        if response.is_success:
            return
        try:
            error_code = response.json().get("errorCode", response.text)
        except ValueError:
            error_code = response.text
        error_class = IGRateLimitError if error_code in RATE_LIMIT_ERROR_CODES else IGApiError
        raise error_class(response.status_code, error_code, path)