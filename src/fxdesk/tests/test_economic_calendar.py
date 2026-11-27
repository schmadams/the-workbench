from datetime import date, datetime

import httpx
import pytest
import respx

from fxdesk.functions import economic_calendar as calendar
from fxdesk.functions import market_db

CURRENT_PAGE = """
<h4><a id="1">2026 FOMC Meetings</a></h4>
<div class="fomc-meeting__month col"><strong>January</strong></div><div class="fomc-meeting__date col">27-28</div>
<div class="fomc-meeting__month col"><strong>Apr/May</strong></div><div class="fomc-meeting__date col">30-1*</div>
<div class="fomc-meeting__month col"><strong>August</strong></div><div class="fomc-meeting__date col">22 (notation vote)</div>
<h4><a id="2">2025 FOMC Meetings</a></h4>
<div class="fomc-meeting__month col"><strong>December</strong></div><div class="fomc-meeting__date col">9-10*</div>
"""

HISTORY_PAGE = """
<h5 class="panel-heading">Jan/Feb 31-1 Meeting - 2017</h5>
<h5 class="panel-heading">March 14-15 Meeting - 2017</h5>
<h5 class="panel-heading">April 10 Conference Call - 2017</h5>
"""


def test_fed_current_page():
    rows = calendar.parse_fed_current(CURRENT_PAGE)
    assert [row["event_date"] for row in rows] == [date(2026, 1, 28), date(2026, 5, 1), date(2025, 12, 10)]  # the notation vote is skipped
    # 14:00 New York: 19:00 UTC in winter, 18:00 in US summer time
    assert rows[0]["event_time"] == datetime(2026, 1, 28, 19, 0)
    assert rows[1]["event_time"] == datetime(2026, 5, 1, 18, 0)
    assert rows[1]["previous"] == "with projections"
    assert {row["category"] for row in rows} == {"FOMC"}


def test_fed_history_page_skips_conference_calls():
    rows = calendar.parse_fed_history(HISTORY_PAGE, 2017)
    assert [row["event_date"] for row in rows] == [date(2017, 2, 1), date(2017, 3, 15)]


def test_faireconomy_keeps_important_us_events():
    items = [
        {"title": "CPI m/m", "country": "USD", "date": "2026-12-10T08:30:00-05:00", "impact": "High", "forecast": "0.3%", "previous": "0.2%"},
        {"title": "Federal Funds Rate", "country": "USD", "date": "2026-12-09T14:00:00-05:00", "impact": "High", "forecast": "3.75%", "previous": "4.00%"},
        {"title": "Crude Oil Inventories", "country": "USD", "date": "2026-12-09T10:30:00-05:00", "impact": "Low", "forecast": "", "previous": ""},
        {"title": "CPI y/y", "country": "GBP", "date": "2026-12-09T02:00:00-05:00", "impact": "High", "forecast": "", "previous": ""},
    ]
    rows = calendar.parse_faireconomy(items)
    assert [(row["name"], row["category"], row["importance"]) for row in rows] == [("CPI m/m", "CPI", 3), ("Federal Funds Rate", "FOMC", 3)]
    assert rows[0]["event_time"] == datetime(2026, 12, 10, 13, 30)
    assert (rows[0]["forecast"], rows[0]["previous"]) == ("0.3%", "0.2%")


@respx.mock
def test_fred_release_dates(tmp_path):
    releases = [{"id": index, "name": release.name} for index, release in enumerate(calendar.FRED_RELEASES, start=1)]
    respx.get(f"{calendar.FRED_API}/releases").mock(return_value=httpx.Response(200, json={"releases": releases}))
    respx.get(f"{calendar.FRED_API}/release/dates").mock(return_value=httpx.Response(200, json={"release_dates": [{"release_id": 1, "date": "2026-12-10"}]}))

    engine = market_db.make_engine(tmp_path / "market.db")
    with engine.begin() as connection:
        rows = calendar.fetch_fred_releases(httpx.Client(), connection, None, "test-key", date(2026, 1, 1))
        stored = connection.execute(market_db.raw_responses.select()).mappings().all()
    assert len(rows) == len(calendar.FRED_RELEASES)
    cpi = next(row for row in rows if row["category"] == "CPI")
    assert (cpi["event_date"], cpi["event_time"], cpi["importance"]) == (date(2026, 12, 10), datetime(2026, 12, 10, 13, 30), 3)
    assert all("test-key" not in (row["params"] or "") for row in stored)  # the API key never reaches the raw layer


@respx.mock
def test_fred_renamed_release_fails_loudly(tmp_path):
    respx.get(f"{calendar.FRED_API}/releases").mock(return_value=httpx.Response(200, json={"releases": [{"id": 1, "name": "Something else"}]}))
    engine = market_db.make_engine(tmp_path / "market.db")
    with pytest.raises(ValueError, match="no release named"), engine.begin() as connection:
        calendar.fetch_fred_releases(httpx.Client(), connection, None, "test-key", date(2026, 1, 1))


def test_events_upsert_keeps_consensus_current(tmp_path):
    engine = market_db.make_engine(tmp_path / "market.db")
    row = {"event_date": date(2026, 12, 10), "event_time": datetime(2026, 12, 10, 13, 30), "name": "CPI m/m", "category": "CPI", "importance": 3, "source": "FAIRECONOMY", "forecast": "0.3%", "previous": "0.2%"}
    with engine.begin() as connection:
        market_db.save_events(connection, [row])
        market_db.save_events(connection, [{**row, "forecast": "0.4%"}])
        stored = connection.execute(market_db.events.select()).mappings().all()
    assert len(stored) == 1 and stored[0]["forecast"] == "0.4%"


def test_old_market_db_gets_new_columns(tmp_path):
    # a file made before the events table had forecast/previous/updated_at gains them on open, rows intact
    import sqlite3

    path = tmp_path / "old.db"
    with sqlite3.connect(path) as old:
        old.execute("CREATE TABLE events (event_id INTEGER PRIMARY KEY, event_date DATE NOT NULL, event_time DATETIME, name VARCHAR NOT NULL, category VARCHAR NOT NULL, importance INTEGER, source VARCHAR NOT NULL, UNIQUE (event_date, name))")
        old.execute("INSERT INTO events (event_date, name, category, source) VALUES ('2026-01-28', 'FOMC rate decision', 'FOMC', 'FED')")
    engine = market_db.make_engine(path)
    with engine.connect() as connection:
        stored = connection.execute(market_db.events.select()).mappings().one()
    assert stored["name"] == "FOMC rate decision" and stored["forecast"] is None
