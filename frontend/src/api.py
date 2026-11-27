"""The website's only way to the backend. Widgets call these functions and never build URLs themselves.

Failures come back as ApiError, with a message fit to show inside a widget rather than a stack trace.
"""

import threading

import requests

from config import API_BASE_URL, API_TIMEOUT_SECONDS

CONNECT_TIMEOUT_SECONDS = 3  # the backend runs on this machine: if it can't connect quickly, it isn't running

_local = threading.local()


class ApiError(Exception):
    """A backend call failed; str(error) is fit to show in a widget."""


def _session() -> requests.Session:
    # one keep-alive session per thread (requests sessions aren't safe to share between threads)
    if not hasattr(_local, "session"):
        _local.session = requests.Session()
    return _local.session


def get(path: str, params: dict | None = None):
    try:
        response = _session().get(f"{API_BASE_URL}{path}", params=params, timeout=(CONNECT_TIMEOUT_SECONDS, API_TIMEOUT_SECONDS))
    except requests.ConnectionError as error:
        raise ApiError("The Workbench API isn't running (start it with: uv run python -m invoke dev-all).") from error
    except requests.Timeout as error:
        raise ApiError(f"The API took longer than {API_TIMEOUT_SECONDS} seconds to answer.") from error
    if response.ok:
        return response.json()
    try:
        detail = response.json().get("detail", response.text)
    except ValueError:
        detail = response.text
    raise ApiError(f"The API answered {response.status_code}: {detail}")


# --- book ---------------------------------------------------------------

def account():
    return get("/book/account")


def positions():
    return get("/book/positions")


def pnl(days: int = 365):
    return get("/book/pnl", {"days": days})


def trades(days: int = 365):
    return get("/book/trades", {"days": days})


# --- analysis -----------------------------------------------------------

def price(period: str):
    return get("/analysis/price", {"period": period})


def volatility(period: str):
    return get("/analysis/volatility", {"period": period})


def options(expiry: str | None = None):
    return get("/analysis/options", {"expiry": expiry} if expiry else None)


def sentiment():
    return get("/analysis/sentiment")


def data_status():
    return get("/analysis/data-status")
