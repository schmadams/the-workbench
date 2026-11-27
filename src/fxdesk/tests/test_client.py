import json

import httpx
import pytest
import respx

from fxdesk.functions.client import IGClient, IGRateLimitError
from fxdesk.functions.config import Settings
from fxdesk.functions.rate_limit import IGRateLimits, SlidingWindowLimiter

BASE_URL = "https://demo-api.ig.com/gateway/deal"


@pytest.fixture
def settings():
    return Settings(_env_file=None, ig_environment="DEMO", ig_username_demo="demo_user", ig_password_demo="demo_pass", ig_api_key_demo="demo_key", ig_account_id_demo="SPREADBET1")


def make_client(settings):
    return IGClient(settings, http_client=httpx.Client(base_url=BASE_URL), rate_limits=IGRateLimits(sleep=lambda seconds: None))


def login_response(account_id, token):
    return httpx.Response(200, headers={"CST": f"cst-{token}", "X-SECURITY-TOKEN": f"xst-{token}"}, json={"currentAccountId": account_id})


@respx.mock
def test_account_switch_refreshes_security_token(settings):
    respx.post(f"{BASE_URL}/session").mock(return_value=login_response("CFD1", "login"))
    # IG returns an account-specific token on switch
    switch_route = respx.put(f"{BASE_URL}/session").mock(return_value=httpx.Response(200, headers={"X-SECURITY-TOKEN": "xst-spreadbet"}, json={}))
    accounts_route = respx.get(f"{BASE_URL}/accounts").mock(return_value=httpx.Response(200, json={"accounts": []}))

    client = make_client(settings)
    client.get_accounts()

    assert json.loads(switch_route.calls[0].request.content)["accountId"] == "SPREADBET1"
    assert client.current_account_id == "SPREADBET1"
    assert accounts_route.calls[0].request.headers["X-SECURITY-TOKEN"] == "xst-spreadbet"
    assert accounts_route.calls[0].request.headers["CST"] == "cst-login"


@respx.mock
def test_rate_limit_raises_typed_error_without_relogin(settings):
    login_route = respx.post(f"{BASE_URL}/session").mock(return_value=login_response("SPREADBET1", "1"))
    respx.get(f"{BASE_URL}/markets").mock(return_value=httpx.Response(403, json={"errorCode": "error.public-api.exceeded-api-key-allowance"}))

    with pytest.raises(IGRateLimitError):
        make_client(settings).search_markets("EUR/USD")
    assert login_route.call_count == 1


@respx.mock
def test_expired_session_logs_in_again_once(settings):
    login_route = respx.post(f"{BASE_URL}/session").mock(side_effect=[login_response("SPREADBET1", "1"), login_response("SPREADBET1", "2")])
    markets_route = respx.get(f"{BASE_URL}/markets").mock(side_effect=[httpx.Response(401, json={"errorCode": "error.security.client-token-invalid"}), httpx.Response(200, json={"markets": []})])

    assert make_client(settings).search_markets("EUR/USD") == []
    assert login_route.call_count == 2
    assert markets_route.calls[1].request.headers["CST"] == "cst-2"


def test_limiter_waits_when_window_is_full():
    current_time = [0.0]
    slept = []

    def fake_sleep(seconds):
        slept.append(seconds)
        current_time[0] += seconds

    limiter = SlidingWindowLimiter(max_requests=2, window_seconds=60, clock=lambda: current_time[0], sleep=fake_sleep)
    for _ in range(3):
        limiter.acquire()
    assert slept == [60.0]


def test_credentials_follow_environment():
    settings = Settings(_env_file=None, ig_username_demo="d", ig_api_key_demo="dk", ig_username_live="l", ig_api_key_live="lk")
    assert (settings.ig_username, settings.ig_api_key.get_secret_value()) == ("d", "dk")
    live_settings = Settings(_env_file=None, ig_environment="LIVE", ig_username_live="l", ig_api_key_live="lk")
    assert (live_settings.ig_username, live_settings.ig_api_key.get_secret_value()) == ("l", "lk")
    with pytest.raises(RuntimeError):
        live_settings.assert_safe_to_trade()