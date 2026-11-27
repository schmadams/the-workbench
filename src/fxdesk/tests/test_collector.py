import json
from datetime import datetime

import httpx
import pytest
import respx
from sqlalchemy import select

from fxdesk.functions import collector, market_db
from fxdesk.functions.client import IGClient
from fxdesk.functions.config import Settings
from fxdesk.functions.option_chain import parse_option_epic, quote_rows_from_search, strikes_around
from fxdesk.functions.rate_limit import IGRateLimits

BASE_URL = "https://demo-api.ig.com/gateway/deal"
US500 = "IX.D.SPTRD.DAILY.IP"
VIX_CSV = "DATE,OPEN,HIGH,LOW,CLOSE\n11/26/2026,27.18,27.54,26.57,26.80\n"


# --- option chain ------------------------------------------------------


def test_parse_option_epic():
    option = parse_option_epic("OP.D.SPXWEEK.7250P.IP")
    assert (option.series, option.strike, option.option_type) == ("SPXWEEK", 7250.0, "PUT")
    assert parse_option_epic("OP.D.VIX2.1000P.IP") is None  # a VIX option, not the US 500
    assert parse_option_epic("IX.D.SPTRD.DAILY.IP") is None


def test_strikes_around_spot():
    strikes = strikes_around(7260.0)
    assert (strikes[0], strikes[-1], len(strikes)) == (6900, 7600, 15)


def test_quote_rows_keep_only_the_searched_strike():
    results = [
        {"epic": "OP.D.SPX5.7250C.IP", "expiry": "DEC-26", "bid": 161.88, "offer": 164.22},
        {"epic": "OP.D.SPX5.72500C.IP", "expiry": "DEC-26", "bid": 1, "offer": 2},  # a different strike the search also matched
        {"epic": "KA.D.VUSDLN.DAILY.IP", "expiry": "DFB", "bid": 90, "offer": 91},
    ]
    rows = quote_rows_from_search(results, 7250)
    assert [(row["epic"], row["option_type"], row["expiry"]) for row in rows] == [("OP.D.SPX5.7250C.IP", "CALL", "DEC-26")]


def test_bar_window_starts_on_a_saturday_at_least_a_week_back():
    start = collector.bar_window_start(datetime(2026, 11, 27, 20, 45))  # a Friday
    assert start == datetime(2026, 11, 14)
    assert start.weekday() == 5


# --- a full run against a faked IG -------------------------------------


@pytest.fixture
def client():
    settings = Settings(_env_file=None, ig_username_demo="u", ig_password_demo="p", ig_api_key_demo="k", ig_account_id_demo="SPREADBET1")
    return IGClient(settings, http_client=httpx.Client(base_url=BASE_URL), rate_limits=IGRateLimits(sleep=lambda seconds: None))


@pytest.fixture
def engine(tmp_path):
    return market_db.make_engine(tmp_path / "market.db")


@pytest.fixture(autouse=True)
def no_free_series_downloads(monkeypatch):
    # the Cboe and FRED extras are tested in test_panel_backfill; here they just succeed without the network
    monkeypatch.setattr(collector, "collect_series", lambda connection, series, run_id: 0)
    monkeypatch.setattr(collector, "collect_calendar", lambda connection, run_id: {"FED": 0})


def mock_ig(options_status=200):
    respx.post(f"{BASE_URL}/session").mock(return_value=httpx.Response(200, headers={"CST": "c", "X-SECURITY-TOKEN": "x"}, json={"currentAccountId": "SPREADBET1"}))
    respx.get(f"{BASE_URL}/markets/{US500}").mock(return_value=httpx.Response(200, json={"snapshot": {"bid": 7259.75, "offer": 7260.25, "marketStatus": "TRADEABLE"}}))
    bar = {"snapshotTime": "2026/11/27 00:00:00", **{key: {"bid": 7260.0, "ask": 7260.5} for key in ("openPrice", "highPrice", "lowPrice", "closePrice")}}
    respx.get(f"{BASE_URL}/prices/{US500}").mock(return_value=httpx.Response(200, json={"prices": [bar], "metadata": {"allowance": {"remainingAllowance": 6000}}}))
    respx.get(f"{BASE_URL}/clientsentiment/US500").mock(return_value=httpx.Response(200, json={"marketId": "US500", "longPositionPercentage": 69, "shortPositionPercentage": 31}))
    respx.get(f"{BASE_URL}/clientsentiment/VOLIN").mock(return_value=httpx.Response(200, json={"marketId": "VOLIN", "longPositionPercentage": 60, "shortPositionPercentage": 40}))

    def search(request):
        if options_status != 200:
            return httpx.Response(options_status, json={"errorCode": "error.public-api.exceeded-api-key-allowance"})
        strike = request.url.params["searchTerm"].split()[-1]
        markets = [{"epic": f"OP.D.SPX5.{strike}{side}.IP", "expiry": "DEC-26", "bid": 100.0, "offer": 102.0} for side in "CP"]
        return httpx.Response(200, json={"markets": markets})

    respx.get(f"{BASE_URL}/markets").mock(side_effect=search)


@respx.mock
def test_full_run_stores_every_part(client, engine, monkeypatch):
    mock_ig()
    monkeypatch.setattr(collector, "fetch_vix_history_csv", lambda: (VIX_CSV, 200))

    collection = collector.DailyCollection(client, engine)
    assert collection.run() == "ok"

    counts = market_db.table_row_counts(engine)
    assert counts["sentiment"] == 2
    assert counts["option_quotes"] == 15 * 2  # 15 strikes, a call and a put each
    assert counts["daily_bars"] == 2  # the US 500 day and the VIX day
    assert counts["raw_responses"] == 1 + 1 + 2 + 15 + 1
    with engine.connect() as connection:
        run = connection.execute(select(market_db.collector_runs)).mappings().one()
        quote = connection.execute(select(market_db.option_quotes)).mappings().first()
    assert (run["status"], run["notes"]) == ("ok", None)
    assert run["request_count"] == client.request_count
    assert (quote["underlying_bid"], quote["underlying_offer"]) == (7259.75, 7260.25)


@respx.mock
def test_rate_limit_keeps_what_was_collected(client, engine, monkeypatch):
    mock_ig(options_status=403)
    monkeypatch.setattr(collector, "fetch_vix_history_csv", lambda: (VIX_CSV, 200))

    collection = collector.DailyCollection(client, engine)
    assert collection.run() == "partial"

    counts = market_db.table_row_counts(engine)
    assert (counts["sentiment"], counts["option_quotes"], counts["daily_bars"]) == (2, 0, 2)  # Cboe still ran
    with engine.connect() as connection:
        notes = json.loads(connection.execute(select(market_db.collector_runs.c.notes)).scalar())
    assert notes == ["option quotes: IG rate limit (error.public-api.exceeded-api-key-allowance)"]


@respx.mock
def test_cboe_failure_is_partial_not_lost(client, engine, monkeypatch):
    mock_ig()

    def cboe_down():
        raise httpx.ConnectError("cboe unreachable")

    monkeypatch.setattr(collector, "fetch_vix_history_csv", cboe_down)
    collection = collector.DailyCollection(client, engine)
    assert collection.run() == "partial"
    assert market_db.table_row_counts(engine)["option_quotes"] == 30
    assert collection.problems == ["Cboe VIX: cboe unreachable"]
