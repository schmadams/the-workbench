import json
from datetime import date, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from fxdesk.functions import market_db
from fxdesk.functions.config import Settings

US500 = "IX.D.SPTRD.DAILY.IP"


@pytest.fixture
def engine(tmp_path):
    return market_db.make_engine(tmp_path / "market.db")


def bar(trading_date, close, **overrides):
    return {"instrument": US500, "trading_date": trading_date, "source": "IG", "open": close - 10, "high": close + 5, "low": close - 15, "close": close, "close_bid": close - 0.35, "close_ask": close + 0.35, "volume": None, "bars_merged": 1, **overrides}


def test_creates_every_table_empty(engine):
    assert market_db.table_row_counts(engine) == {"collector_runs": 0, "raw_responses": 0, "daily_bars": 0, "sentiment": 0, "option_quotes": 0, "backfill_state": 0, "events": 0}


def test_later_pull_of_the_same_day_replaces_the_bar(engine):
    with engine.begin() as connection:
        market_db.upsert_daily_bars(connection, [bar(date(2026, 11, 26), 7230.0), bar(date(2026, 11, 27), 7250.0)])
        # the 27th was a partial day when first pulled; the evening pull has the final close
        market_db.upsert_daily_bars(connection, [bar(date(2026, 11, 27), 7262.0, bars_merged=2)])

    with engine.connect() as connection:
        rows = connection.execute(select(market_db.daily_bars).order_by(market_db.daily_bars.c.trading_date)).mappings().all()
        assert [row["close"] for row in rows] == [7230.0, 7262.0]
        assert rows[1]["bars_merged"] == 2
        assert market_db.latest_bar_date(connection, US500, "IG") == date(2026, 11, 27)
        assert market_db.latest_bar_date(connection, US500, "CBOE") is None


def test_run_lifecycle_and_raw_layer(engine):
    with engine.begin() as connection:
        run_id = market_db.start_run(connection, "daily")
        raw_id = market_db.save_raw(connection, "IG", f"/prices/{US500}", body='{"prices": []}', params={"resolution": "DAY"}, status_code=200, run_id=run_id)
        market_db.finish_run(connection, run_id, "partial", request_count=7, problems=["sentiment: rate limited"])

    with engine.connect() as connection:
        run = connection.execute(select(market_db.collector_runs)).mappings().one()
        raw = connection.execute(select(market_db.raw_responses)).mappings().one()
    assert (run["status"], run["request_count"], json.loads(run["notes"])) == ("partial", 7, ["sentiment: rate limited"])
    assert run["finished_at"] >= run["started_at"]
    assert (raw["raw_id"], raw["run_id"], json.loads(raw["params"])) == (raw_id, run_id, {"resolution": "DAY"})


def test_duplicate_snapshots_are_ignored(engine):
    taken_at = datetime(2026, 11, 27, 21, 30)
    quote = {"taken_at": taken_at, "epic": "OP.D.SPX5.7250C.IP", "series": "SPX5", "expiry": "DEC-26", "strike": 7250.0, "option_type": "CALL", "bid": 161.88, "offer": 164.22, "underlying_bid": 7258.2, "underlying_offer": 7258.7}
    with engine.begin() as connection:
        market_db.save_sentiment(connection, "US500", 69.0, 31.0, taken_at=taken_at)
        market_db.save_sentiment(connection, "US500", 69.0, 31.0, taken_at=taken_at)
        market_db.save_option_quotes(connection, [quote])
        market_db.save_option_quotes(connection, [quote])
    counts = market_db.table_row_counts(engine)
    assert (counts["sentiment"], counts["option_quotes"]) == (1, 1)


def test_foreign_keys_are_enforced(engine):
    with pytest.raises(IntegrityError), engine.begin() as connection:
        market_db.save_raw(connection, "IG", "/prices", body="{}", run_id=999)


def test_each_environment_gets_its_own_ledger(tmp_path):
    demo = Settings(_env_file=None, data_dir=tmp_path)
    live = Settings(_env_file=None, data_dir=tmp_path, ig_environment="LIVE")
    assert demo.market_db_path == live.market_db_path == tmp_path / "market.db"
    assert (demo.ledger_db_path.name, live.ledger_db_path.name) == ("ledger_demo.db", "ledger_live.db")
