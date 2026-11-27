"""The API against a temporary market.db and a faked IG."""

from datetime import date, datetime, timedelta

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend import database, ig
from backend.main import app
from backend.services import analysis
from fxdesk.functions import market_db
from fxdesk.functions.models import Position, Transaction

US500 = "IX.D.SPTRD.DAILY.IP"


@pytest.fixture
def engine(tmp_path, monkeypatch):
    engine = market_db.make_engine(tmp_path / "market.db")
    monkeypatch.setattr(database, "market_engine", lambda: engine)
    monkeypatch.setattr(analysis, "market_engine", lambda: engine)
    return engine


@pytest.fixture
def client():
    return TestClient(app)


def seed_market_data(engine, sessions: int = 900):
    generator = np.random.default_rng(3)
    day, level, bars, vix = date(2023, 1, 3), 4000.0, [], []
    while len(bars) < sessions:
        if day.weekday() < 5:
            move = generator.normal(0, 0.01)
            high, low = level * (1 + abs(move) + 0.003), level * (1 - abs(move) - 0.003)
            close = level * (1 + move)
            bars.append({"instrument": US500, "trading_date": day, "source": "IG", "open": level, "high": max(high, close), "low": min(low, close), "close": close, "close_bid": close - 0.35, "close_ask": close + 0.35, "volume": None, "bars_merged": 1, "raw_id": None})
            vix.append({"instrument": "CBOE:VIX", "trading_date": day, "source": "CBOE", "open": None, "high": None, "low": None, "close": 18 + 4 * abs(move) * 100, "close_bid": None, "close_ask": None, "volume": None, "bars_merged": 1, "raw_id": None})
            level = close
        day += timedelta(days=1)
    with engine.begin() as connection:
        market_db.upsert_daily_bars(connection, bars + vix)
    return level


def test_price_and_volatility(engine, client):
    seed_market_data(engine)
    price = client.get("/analysis/price", params={"period": "ALL"}).json()
    assert len(price["dates"]) > 800 and price["latest"]["close"] > 0

    vol = client.get("/analysis/volatility", params={"period": "6M"}).json()
    forecast = vol["forecast"]
    assert forecast["model"] == "HAR + VIX"
    assert forecast["next_day_low"] < forecast["next_day"] < forecast["next_day_high"]
    assert 2 < forecast["next_day"] < 80 and forecast["next_day_move_points"] > 0
    assert len(vol["dates"]) == len(vol["realised_21d"]) == len(vol["vix"])
    assert client.get("/analysis/price", params={"period": "2W"}).status_code == 422  # unknown periods are refused


def test_option_smile_recovers_the_vol_it_was_priced_with(engine, client):
    taken_at = datetime(2026, 11, 27, 20, 45)
    spot, rate, true_vol = 7000.0, 0.04, 0.20
    expires_at = datetime(2026, 12, 18, 14, 30)  # DEC-26: the third Friday
    years = (expires_at - taken_at).total_seconds() / (365.25 * 24 * 3600)
    forward = spot * 1.002
    quotes = []
    for strike in range(6650, 7400, 50):
        for option_type in ("CALL", "PUT"):
            mid = analysis.black76_price(forward, strike, years, rate, true_vol, option_type == "CALL")
            quotes.append({"taken_at": taken_at, "epic": f"OP.D.SPX5.{strike}{option_type[0]}.IP", "series": "SPX5", "expiry": "DEC-26", "strike": float(strike), "option_type": option_type, "bid": mid - 0.5, "offer": mid + 0.5, "underlying_bid": spot - 0.25, "underlying_offer": spot + 0.25})
    with engine.begin() as connection:
        market_db.save_option_quotes(connection, quotes)
        market_db.upsert_daily_bars(connection, [{"instrument": "FRED:SOFR", "trading_date": date(2026, 11, 26), "source": "FRED", "open": None, "high": None, "low": None, "close": 4.0, "close_bid": None, "close_ask": None, "volume": None, "bars_merged": 1, "raw_id": None}])

    smile = client.get("/analysis/options").json()
    assert smile["expiry"] == "DEC-26"
    assert smile["forward"] == pytest.approx(forward, abs=0.5)
    vols = [row["implied_vol"] for row in smile["strikes"] if row["implied_vol"] is not None]
    assert len(vols) >= 10
    assert all(abs(vol - 20.0) < 0.5 for vol in vols)


def test_expiry_labels():
    assert analysis.expiry_date("27-NOV-26") == date(2026, 11, 27)
    assert analysis.expiry_date("DEC-26") == date(2026, 12, 18)
    assert analysis.expiry_date("MAR-27") == date(2027, 3, 19)
    assert analysis.expiry_date("junk") is None


class FakeIG:
    def __init__(self):
        self.calls = 0
        self.current_account_id = "SB1"
        self.settings = type("Settings", (), {"ig_environment": "DEMO"})()

    def get_accounts(self):
        self.calls += 1
        return [{"accountId": "SB1", "accountName": "Spread bet", "currency": "GBP", "balance": {"balance": 10_250.0, "deposit": 120.0, "profitLoss": 35.0, "available": 10_130.0}}]

    def get_positions(self):
        self.calls += 1
        item = {"position": {"dealId": "D1", "direction": "BUY", "size": 1.0, "level": 7000.0, "stopLevel": 6900.0, "createdDateUTC": "2026-11-25T15:00:00"}, "market": {"epic": US500, "instrumentName": "US 500", "bid": 7035.0, "offer": 7035.5, "marketStatus": "TRADEABLE"}}
        return [Position.from_ig(item)]

    def get_transactions(self, start):
        self.calls += 1
        lines = [
            ("2026-10-24T11:25:25", "DEPO", "Bank Deposit", "£10,000.00"),
            ("2026-11-20T21:00:00", "DEAL", "US 500", "£250.00"),
            ("2026-11-21T22:00:00", "CHRG", "US 500 funding", "£-12.50"),
            ("2026-11-24T21:00:00", "DEAL", "US 500", "-£40.00"),
        ]
        return [Transaction.from_ig({"dateUtc": when, "transactionType": kind, "instrumentName": name, "profitAndLoss": amount, "reference": "R", "size": "+1", "openLevel": "7000", "closeLevel": "7010"}) for when, kind, name, amount in reversed(lines)]


def test_book_from_ig_with_caching(client, monkeypatch):
    fake = FakeIG()
    monkeypatch.setattr(ig, "client", lambda: fake)
    ig.clear_cache()

    account = client.get("/book/account").json()
    assert (account["balance"], account["environment"]) == (10_250.0, "DEMO")
    position = client.get("/book/positions").json()[0]
    assert (position["pnl"], position["stop_level"]) == (35.0, 6900.0)

    pnl = client.get("/book/pnl").json()
    assert pnl["realised_total"] == pytest.approx(197.5)  # the deposit isn't PnL
    assert (pnl["trading"], pnl["costs"]) == (210.0, -12.5)
    assert [day["cumulative"] for day in pnl["days"]] == [250.0, 237.5, 197.5]

    trades = client.get("/book/trades").json()
    assert [trade["is_cash"] for trade in trades].count(True) == 1

    calls_before = fake.calls
    client.get("/book/account")
    client.get("/book/pnl")
    assert fake.calls == calls_before  # served from the cache, not IG
    ig.clear_cache()
