from datetime import date, datetime, timedelta

import httpx
import pytest
import respx
from sqlalchemy import select

from fxdesk.functions import market_db
from fxdesk.functions.client import IGClient
from fxdesk.functions.config import Settings
from fxdesk.functions.free_series import FREE_SERIES, series_rows
from fxdesk.functions.panel import PANEL, PanelMarket
from fxdesk.functions.panel_backfill import PanelBackfill, saturday_on_or_before
from fxdesk.functions.rate_limit import IGRateLimits

BASE_URL = "https://demo-api.ig.com/gateway/deal"
TODAY = date(2026, 11, 27)
MARKETS = (PanelMarket("Test Index", "IX.D.TEST.DAILY.IP", "index"), PanelMarket("Test FX", "CS.D.TEST.TODAY.IP", "fx"))


class FakeIGHistory:
    """Serves IG-style daily bars (Sunday evening bars included) from first_day onwards, with a weekly allowance."""

    def __init__(self, first_day: date, allowance: int = 10_000):
        self.first_day = first_day
        self.allowance = allowance
        self.requests = []

    def __call__(self, request):
        start = datetime.fromisoformat(request.url.params["from"]).date()
        end = datetime.fromisoformat(request.url.params["to"]).date()
        self.requests.append((request.url.path.split("/")[-1], start, end))
        prices = []
        day = max(start, self.first_day)
        while day <= min(end, TODAY):
            if day.weekday() != 5:  # nothing on Saturdays
                level = 1000 + (day - self.first_day).days
                price = {"bid": level - 0.5, "ask": level + 0.5}
                prices.append({"snapshotTime": f"{day:%Y/%m/%d} 00:00:00", "openPrice": price, "highPrice": price, "lowPrice": price, "closePrice": price})
            day += timedelta(days=1)
        self.allowance -= len(prices)
        return httpx.Response(200, json={"prices": prices, "metadata": {"allowance": {"remainingAllowance": self.allowance}}})


@pytest.fixture
def engine(tmp_path):
    return market_db.make_engine(tmp_path / "market.db")


def make_client():
    settings = Settings(_env_file=None, ig_username_demo="u", ig_password_demo="p", ig_api_key_demo="k", ig_account_id_demo="SPREADBET1")
    return IGClient(settings, http_client=httpx.Client(base_url=BASE_URL), rate_limits=IGRateLimits(sleep=lambda seconds: None))


def mock_ig(history: FakeIGHistory):
    respx.post(f"{BASE_URL}/session").mock(return_value=httpx.Response(200, headers={"CST": "c", "X-SECURITY-TOKEN": "x"}, json={"currentAccountId": "SPREADBET1"}))
    respx.get(url__regex=rf"{BASE_URL}/prices/.*").mock(side_effect=history)


def test_saturday_on_or_before():
    assert saturday_on_or_before(date(2026, 11, 27)) == datetime(2026, 11, 21)  # Friday
    assert saturday_on_or_before(date(2026, 11, 21)) == datetime(2026, 11, 21)  # Saturday itself
    assert saturday_on_or_before(date(2026, 11, 23)) == datetime(2026, 11, 21)  # Monday


@respx.mock
def test_fills_ten_years_and_keeps_every_monday_merged(engine):
    history = FakeIGHistory(first_day=date(2010, 1, 1))
    mock_ig(history)
    backfill = PanelBackfill(make_client(), engine, markets=MARKETS[:1], today=TODAY)
    assert backfill.run() == "ok"

    progress = backfill.progress()[0]
    assert progress["complete"]
    assert progress["earliest"] <= date(2016, 12, 11)
    with engine.connect() as connection:
        rows = connection.execute(select(market_db.daily_bars.c.trading_date, market_db.daily_bars.c.bars_merged)).all()
    # every Monday after the first slice's start carries its Sunday bar, including those on slice edges
    mondays = [merged for trading_date, merged in rows if trading_date.weekday() == 0 and trading_date > progress["earliest"] + timedelta(days=7)]
    assert mondays and all(merged == 2 for merged in mondays)
    assert all(trading_date.weekday() < 5 for trading_date, _ in rows)
    assert len(history.requests) == 1 + 10  # the allowance probe, then ten one-year slices


@respx.mock
def test_stops_at_the_reserve_and_resumes_next_week(engine):
    history = FakeIGHistory(first_day=date(2010, 1, 1), allowance=3000)
    mock_ig(history)
    first_run = PanelBackfill(make_client(), engine, markets=MARKETS, today=TODAY)
    assert first_run.run() == "partial"
    assert first_run.remaining_allowance >= 1000 - 330  # never ran past the reserve by more than one slice
    first_progress = first_run.progress()
    assert not first_progress[0]["complete"]
    assert first_progress[1]["days"] == 0  # the second market waits its turn

    history.allowance = 10_000  # a new week
    requests_before_second_run = len(history.requests)
    second_run = PanelBackfill(make_client(), engine, markets=MARKETS, today=TODAY)
    assert second_run.run() == "ok"
    assert all(row["complete"] for row in second_run.progress())
    # the second run carried on from where the first stopped: only the missing years (no top-up, it was already current)
    first_market_slices = [request for request in history.requests[requests_before_second_run:] if request[0] == MARKETS[0].epic]
    first_run_slices = requests_before_second_run
    assert len(first_market_slices) == 1 + (10 - (first_run_slices - 1))  # probe, then the years the first run missed


@respx.mock
def test_short_history_is_marked_and_not_asked_again(engine):
    history = FakeIGHistory(first_day=date(2022, 3, 1))
    mock_ig(history)
    assert PanelBackfill(make_client(), engine, markets=MARKETS[:1], today=TODAY).run() == "partial"
    requests_first_run = len(history.requests)

    rerun = PanelBackfill(make_client(), engine, markets=MARKETS[:1], today=TODAY)
    rerun.run()
    assert rerun.progress()[0]["complete"]
    assert len(history.requests) - requests_first_run <= 2  # only the probe and a top-up, no more digging


def test_panel_epics_are_unique():
    assert len({market.epic for market in PANEL}) == len(PANEL) == 20


def test_free_series_parsing():
    by_name = {series.symbol: series for series in FREE_SERIES}
    cboe_ohlc = series_rows(by_name["VIX3M"], "DATE,OPEN,HIGH,LOW,CLOSE\n11/25/2026,28.36,29.93,25.89,26.29\n")
    assert (cboe_ohlc[0]["trading_date"], cboe_ohlc[0]["high"], cboe_ohlc[0]["close"]) == (date(2026, 11, 25), 29.93, 26.29)
    single_value = series_rows(by_name["VVIX"], "DATE,VVIX\n11/25/2026,115.38\n")
    assert (single_value[0]["close"], single_value[0]["open"]) == (115.38, None)
    fred = series_rows(by_name["DGS10"], "observation_date,DGS10\n2026-11-24,4.91\n2026-11-26,\n2026-11-27,.\n")
    assert [(row["trading_date"], row["close"], row["instrument"]) for row in fred] == [(date(2026, 11, 24), 4.91, "FRED:DGS10")]
    with pytest.raises(ValueError, match="missing columns"):
        series_rows(by_name["DGS10"], "DATE,VALUE\n2026-11-24,4.91\n")


@respx.mock
def test_a_run_starting_below_the_reserve_pulls_nothing(engine):
    history = FakeIGHistory(first_day=date(2010, 1, 1), allowance=900)
    mock_ig(history)
    backfill = PanelBackfill(make_client(), engine, markets=MARKETS, today=TODAY)
    assert backfill.run() == "partial"
    assert len(history.requests) == 1  # just the one-day probe
    assert market_db.table_row_counts(engine)["daily_bars"] <= 1
