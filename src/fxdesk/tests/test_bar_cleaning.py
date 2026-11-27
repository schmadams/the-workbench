from datetime import date

import pytest

from fxdesk.functions.bar_cleaning import ig_daily_rows, trading_date_for
from fxdesk.functions.cboe import vix_daily_rows
from fxdesk.functions.models import PriceBar

US500 = "IX.D.SPTRD.DAILY.IP"


def ig_bar(local_time, open_mid, high_mid, low_mid, close_mid, utc_time=None, half_spread=0.35, volume=None):
    def price(level):
        return {"bid": level - half_spread, "ask": level + half_spread}

    item = {"snapshotTime": local_time, "openPrice": price(open_mid), "highPrice": price(high_mid), "lowPrice": price(low_mid), "closePrice": price(close_mid), "lastTradedVolume": volume}
    if utc_time:
        item["snapshotTimeUTC"] = utc_time
    return PriceBar.from_ig(item)


def test_weekend_dates_roll_to_monday():
    assert trading_date_for(date(2026, 11, 22)) == date(2026, 11, 23)  # Sunday
    assert trading_date_for(date(2026, 11, 21)) == date(2026, 11, 23)  # Saturday
    assert trading_date_for(date(2026, 11, 20)) == date(2026, 11, 20)  # Friday stays


def test_sunday_bar_folds_into_monday():
    bars = [
        ig_bar("2026/11/20 00:00:00", 7170, 7200, 6880, 6950, volume=100),  # Friday
        ig_bar("2026/11/22 00:00:00", 6998, 7063, 6976, 7062, volume=10),  # Sunday evening
        ig_bar("2026/11/23 00:00:00", 7062, 7296, 7037, 7236, volume=200),  # Monday
    ]
    rows = ig_daily_rows(US500, [(bar, 1) for bar in bars])

    assert [row["trading_date"] for row in rows] == [date(2026, 11, 20), date(2026, 11, 23)]
    monday = rows[1]
    assert (monday["open"], monday["high"], monday["low"], monday["close"]) == (6998, 7296, 6976, 7236)
    assert monday["close_bid"] == pytest.approx(7235.65)
    assert monday["volume"] == 210
    assert monday["bars_merged"] == 2
    assert rows[0]["bars_merged"] == 1


def test_summer_bar_takes_its_uk_date_not_utc():
    # in British summer time IG stamps the 1 July bar as 30 June 23:00 UTC
    bar = ig_bar("2026/07/01 00:00:00", 6000, 6010, 5990, 6005, utc_time="2026-06-30T23:00:00")
    assert ig_daily_rows(US500, [(bar, 1)])[0]["trading_date"] == date(2026, 7, 1)


def test_overlapping_pulls_do_not_double_count():
    friday = ig_bar("2026/11/20 00:00:00", 7170, 7200, 6880, 6950)
    rows = ig_daily_rows(US500, [(friday, 1), (friday, 2)])
    assert len(rows) == 1
    assert (rows[0]["bars_merged"], rows[0]["raw_id"]) == (1, 2)


def test_cboe_vix_rows():
    csv_text = "DATE,OPEN,HIGH,LOW,CLOSE\n11/25/2026,28.160000,34.950000,27.490000,28.290000\n11/26/2026,27.18,27.54,26.57,26.80\n"
    rows = vix_daily_rows(csv_text, raw_id=7)
    assert [row["trading_date"] for row in rows] == [date(2026, 11, 25), date(2026, 11, 26)]
    assert (rows[1]["close"], rows[1]["source"], rows[1]["instrument"], rows[1]["raw_id"]) == (26.80, "CBOE", "CBOE:VIX", 7)


def test_cboe_format_change_stops_the_run():
    with pytest.raises(ValueError, match="missing columns"):
        vix_daily_rows("Date,Close\n11/26/2026,26.8\n")
