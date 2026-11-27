from datetime import datetime

import pytest

from fxdesk.functions.models import Position, PriceHistory, SentimentReading


def ig_position(direction, level, bid, offer, size=2.0):
    return {
        "position": {"dealId": "DIAAAA1", "direction": direction, "size": size, "level": level, "stopLevel": 5500.0, "limitLevel": None, "createdDateUTC": "2026-11-26T14:30:00"},
        "market": {"epic": "IX.D.SPTRD.DAILY.IP", "instrumentName": "US 500", "bid": bid, "offer": offer, "marketStatus": "TRADEABLE"},
    }


def test_long_pnl_uses_bid():
    position = Position.from_ig(ig_position("BUY", level=6000.0, bid=6010.0, offer=6010.4))
    assert position.close_level == 6010.0
    assert position.unrealised_pnl == pytest.approx(20.0)  # 10 points at £2/pt
    assert position.created_utc == datetime(2026, 11, 26, 14, 30)


def test_short_pnl_uses_offer():
    position = Position.from_ig(ig_position("SELL", level=6000.0, bid=5990.0, offer=5990.4))
    assert position.close_level == 5990.4
    assert position.unrealised_pnl == pytest.approx(19.2)


def test_pnl_is_none_without_quotes():
    assert Position.from_ig(ig_position("BUY", level=6000.0, bid=None, offer=None)).unrealised_pnl is None


def test_price_history_parses_bars_and_allowance():
    payload = {
        "prices": [
            {
                "snapshotTime": "2026/11/25 00:00:00",
                "snapshotTimeUTC": "2026-11-25T00:00:00",
                "openPrice": {"bid": 6000.0, "ask": 6000.4, "lastTraded": None},
                "highPrice": {"bid": 6050.0, "ask": 6050.4, "lastTraded": None},
                "lowPrice": {"bid": 5980.0, "ask": 5980.4, "lastTraded": None},
                "closePrice": {"bid": 6040.0, "ask": 6040.6, "lastTraded": None},
                "lastTradedVolume": 1234,
            },
            {
                # older replies have no snapshotTimeUTC
                "snapshotTime": "2026/11/26 00:00:00",
                "openPrice": {"bid": 6040.0, "ask": 6040.4},
                "highPrice": {"bid": 6060.0, "ask": 6060.4},
                "lowPrice": {"bid": 6020.0, "ask": 6020.4},
                "closePrice": {"bid": None, "ask": None},
            },
        ],
        "metadata": {"allowance": {"remainingAllowance": 9958, "totalAllowance": 10000, "allowanceExpiry": 500000}},
    }
    history = PriceHistory.from_ig("IX.D.SPTRD.DAILY.IP", "DAY", payload)
    assert len(history.bars) == 2
    assert history.bars[0].time_utc == datetime(2026, 11, 25)
    assert history.bars[0].close_mid == pytest.approx(6040.3)
    assert history.bars[0].close_spread == pytest.approx(0.6)
    assert history.bars[1].time_utc == datetime(2026, 11, 26)
    assert history.bars[1].close_mid is None
    assert history.remaining_allowance == 9958


def test_sentiment_reading():
    reading = SentimentReading.from_ig({"marketId": "US500", "longPositionPercentage": 38.0, "shortPositionPercentage": 62.0})
    assert (reading.market_id, reading.long_percent, reading.short_percent) == ("US500", 38.0, 62.0)
