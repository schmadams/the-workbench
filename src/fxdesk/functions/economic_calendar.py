"""The scheduled events that move the US 500, from free sources, into market_db.events.

  FED          FOMC rate decisions, from the Federal Reserve's own calendar pages (2021 onwards on the current page,
               earlier years on one page per year). Decisions are announced at 14:00 New York time on the last day.
  FRED         Release dates for CPI, payrolls, GDP, PCE, retail sales and PPI, past and scheduled, from FRED's API.
               Needs a free key: FRED_API_KEY in ~/.env (register at fred.stlouisfed.org). Skipped without one.
  FAIRECONOMY  The current week's US events with impact ratings and consensus forecasts (the data behind Forex
               Factory). Unofficial and this week only, so the collector saves it daily, building our own history.

BLS's own calendar is not used: it blocks automated requests. Mega-cap earnings have no reliable free source yet.
Unscheduled FOMC decisions (two in March 2020) are stored at 14:00 like the rest; their real times differed.

    uv run python -m fxdesk.functions.economic_calendar      backfills FOMC (2016 onwards), FRED (if keyed) and this week
"""

import json
import os
import re
import ssl
from dataclasses import dataclass
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import httpx
import truststore
from sqlalchemy.engine import Connection

from fxdesk.functions import market_db

NEW_YORK = ZoneInfo("America/New_York")
UTC = ZoneInfo("UTC")
FIRST_YEAR = 2016

FED_CURRENT_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
FED_HISTORY_URL = "https://www.federalreserve.gov/monetarypolicy/fomchistorical{year}.htm"
FRED_API = "https://api.stlouisfed.org/fred"
FAIRECONOMY_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

MONTHS = {name.lower(): number for number, name in enumerate(["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"], start=1)}
MONTHS.update({name[:3].lower(): number for name, number in list(MONTHS.items())})
MONTHS["sept"] = 9


@dataclass(frozen=True)
class FredRelease:
    name: str  # FRED's release name, matched exactly
    category: str
    event_name: str


FRED_RELEASES = (
    FredRelease("Consumer Price Index", "CPI", "CPI"),
    FredRelease("Employment Situation", "PAYROLLS", "Employment Situation (payrolls)"),
    FredRelease("Gross Domestic Product", "GDP", "GDP"),
    FredRelease("Personal Income and Outlays", "PCE", "Personal income and outlays (PCE)"),
    FredRelease("Advance Monthly Sales for Retail and Food Services", "RETAIL", "Retail sales"),
    FredRelease("Producer Price Index", "PPI", "PPI"),
)
DATA_RELEASE_TIME = time(8, 30)  # New York; all six come out at 08:30 (PCE has occasionally been 10:00)
FOMC_DECISION_TIME = time(14, 0)


def http_client() -> httpx.Client:
    return httpx.Client(timeout=60.0, follow_redirects=True, verify=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT), headers={"User-Agent": "Mozilla/5.0 (economic calendar)"})


def new_york_to_utc(day: date, at: time) -> datetime:
    return datetime.combine(day, at, tzinfo=NEW_YORK).astimezone(UTC).replace(tzinfo=None)


# --- Fed ---------------------------------------------------------------


def last_meeting_day(year: int, month_text: str, days_text: str) -> date | None:
    """The decision day of a meeting written as ("January", "27-28"), ("Apr/May", "30-1*") or ("March", "15")."""
    months = [MONTHS.get(part.strip().lower().rstrip(".")) for part in month_text.split("/")]
    days = [int(part) for part in re.findall(r"\d+", days_text)]
    if not days or None in months:
        return None
    return date(year, months[-1], days[-1])


def fomc_rows(decision_day: date, unscheduled: bool, note: str = "") -> dict:
    name = "FOMC rate decision" + (" (unscheduled)" if unscheduled else "")
    return {"event_date": decision_day, "event_time": new_york_to_utc(decision_day, FOMC_DECISION_TIME), "name": name, "category": "FOMC", "importance": 3, "source": "FED", "previous": note or None}


def parse_fed_current(html: str) -> list[dict]:
    """The current calendar page: one panel per year, a row per meeting with its month and days."""
    rows = []
    panels = re.split(r'<h4><a id="\d+">(\d{4}) FOMC Meetings</a></h4>', html)
    for year_text, body in zip(panels[1::2], panels[2::2]):
        for month_text, days_text in re.findall(r'fomc-meeting__month[^>]*>\s*<strong>([^<]+)</strong>.*?fomc-meeting__date[^>]*>([^<]+)<', body, re.S):
            if "notation" in days_text.lower():
                continue  # a written vote (e.g. on a policy statement), not a rate decision
            decision_day = last_meeting_day(int(year_text), month_text, days_text)
            if decision_day:
                # an asterisk marks a meeting with a Summary of Economic Projections (the "dot plot")
                rows.append(fomc_rows(decision_day, unscheduled="unscheduled" in days_text.lower(), note="with projections" if "*" in days_text else ""))
    return rows


def parse_fed_history(html: str, year: int) -> list[dict]:
    """A year's history page: headings like "March 14-15 Meeting - 2017" or "Jan/Feb 31-1 Meeting - 2017"."""
    rows = []
    for heading in re.findall(r"<h5[^>]*>([^<]+)</h5>", html):
        match = re.match(r"\s*([A-Za-z./]+)\s+([\d\-\s]+?)\s*(\(unscheduled\)\s*)?(Meeting|Conference Call)", heading, re.I)
        if not match or match.group(4).lower() != "meeting":
            continue  # conference calls aren't rate decisions on the calendar
        decision_day = last_meeting_day(year, match.group(1), match.group(2))
        if decision_day:
            rows.append(fomc_rows(decision_day, unscheduled=bool(match.group(3)) or "unscheduled" in heading.lower()))
    return rows


def fetch_fomc(client: httpx.Client, connection: Connection, run_id: int | None, history: bool) -> list[dict]:
    response = client.get(FED_CURRENT_URL)
    response.raise_for_status()
    market_db.save_raw(connection, "FED", FED_CURRENT_URL, body=response.text, status_code=response.status_code, run_id=run_id)
    rows = parse_fed_current(response.text)
    if history:
        first_current_year = min((row["event_date"].year for row in rows), default=date.today().year)
        for year in range(FIRST_YEAR, first_current_year):
            url = FED_HISTORY_URL.format(year=year)
            page = client.get(url)
            page.raise_for_status()
            market_db.save_raw(connection, "FED", url, body=page.text, status_code=page.status_code, run_id=run_id)
            rows += parse_fed_history(page.text, year)
    return rows


# --- FRED --------------------------------------------------------------


def fred_api_key() -> str | None:
    from fxdesk.functions.config import Settings

    return os.environ.get("FRED_API_KEY") or Settings().fred_api_key.get_secret_value() or None


def fetch_fred_releases(client: httpx.Client, connection: Connection, run_id: int | None, api_key: str, since: date) -> list[dict]:
    releases = client.get(f"{FRED_API}/releases", params={"api_key": api_key, "file_type": "json", "limit": 1000})
    releases.raise_for_status()
    release_ids = {release["name"]: release["id"] for release in releases.json()["releases"]}
    missing = [release.name for release in FRED_RELEASES if release.name not in release_ids]
    if missing:
        raise ValueError(f"FRED has no release named {missing}; the names in FRED_RELEASES need updating")

    rows = []
    for release in FRED_RELEASES:
        params = {"release_id": release_ids[release.name], "file_type": "json", "realtime_start": since.isoformat(), "realtime_end": "9999-12-31", "include_release_dates_with_no_data": "true", "sort_order": "asc", "limit": 10000}
        response = client.get(f"{FRED_API}/release/dates", params={**params, "api_key": api_key})
        response.raise_for_status()
        # the key is left out of the stored parameters
        market_db.save_raw(connection, "FRED", f"{FRED_API}/release/dates", body=response.text, params=params, status_code=response.status_code, run_id=run_id)
        for item in response.json().get("release_dates", []):
            day = date.fromisoformat(item["date"])
            rows.append({"event_date": day, "event_time": new_york_to_utc(day, DATA_RELEASE_TIME), "name": release.event_name, "category": release.category, "importance": 3 if release.category in {"CPI", "PAYROLLS"} else 2, "source": "FRED"})
    return rows


# --- FairEconomy -------------------------------------------------------

CATEGORY_KEYWORDS = (("FOMC", ("FOMC", "Federal Funds Rate")), ("CPI", ("CPI",)), ("PAYROLLS", ("Non-Farm", "Unemployment Rate")), ("PCE", ("PCE",)), ("GDP", ("GDP",)), ("RETAIL", ("Retail Sales",)), ("PPI", ("PPI",)))
IMPACT = {"High": 3, "Medium": 2, "Low": 1}


def categorise(title: str) -> str:
    return next((category for category, keywords in CATEGORY_KEYWORDS if any(keyword.lower() in title.lower() for keyword in keywords)), "OTHER")


def parse_faireconomy(items: list[dict]) -> list[dict]:
    """This week's US events rated medium or high impact."""
    rows = []
    for item in items:
        if item.get("country") != "USD" or item.get("impact") not in ("High", "Medium"):
            continue
        when = datetime.fromisoformat(item["date"])
        when_utc = when.astimezone(UTC).replace(tzinfo=None)
        rows.append({"event_date": when.astimezone(NEW_YORK).date(), "event_time": when_utc, "name": item["title"], "category": categorise(item["title"]), "importance": IMPACT[item["impact"]], "source": "FAIRECONOMY", "forecast": item.get("forecast") or None, "previous": item.get("previous") or None})
    return rows


def fetch_week_ahead(client: httpx.Client, connection: Connection, run_id: int | None) -> list[dict]:
    response = client.get(FAIRECONOMY_URL)
    response.raise_for_status()
    market_db.save_raw(connection, "FAIRECONOMY", FAIRECONOMY_URL, body=response.text, status_code=response.status_code, run_id=run_id)
    return parse_faireconomy(json.loads(response.text))


# --- runs --------------------------------------------------------------


def collect_calendar(connection: Connection, run_id: int | None = None, history: bool = False, client: httpx.Client | None = None) -> dict[str, int]:
    """Refreshes all three sources; returns rows stored per source. FRED is skipped (not failed) without a key."""
    client = client or http_client()
    stored = {"FED": market_db.save_events(connection, fetch_fomc(client, connection, run_id, history))}
    api_key = fred_api_key()
    if api_key:
        since = date(FIRST_YEAR, 1, 1) if history else date.today().replace(day=1)
        stored["FRED"] = market_db.save_events(connection, fetch_fred_releases(client, connection, run_id, api_key, since))
    stored["FAIRECONOMY"] = market_db.save_events(connection, fetch_week_ahead(client, connection, run_id))
    return stored


def main() -> None:
    from fxdesk.functions.config import Settings

    engine = market_db.make_engine(Settings().market_db_path)
    with engine.begin() as connection:
        run_id = market_db.start_run(connection, "calendar")
    problems = []
    try:
        with engine.begin() as connection:
            stored = collect_calendar(connection, run_id, history=True)
        print(f"Stored: {stored}")
        if "FRED" not in stored:
            problems.append("FRED skipped: no FRED_API_KEY")
            print("FRED skipped: add FRED_API_KEY to ~/.env (free key from fred.stlouisfed.org) for CPI, payrolls and the other release dates.")
    except Exception as error:  # noqa: BLE001 - recorded in the run log
        problems.append(str(error).splitlines()[0][:200])
        raise
    finally:
        with engine.begin() as connection:
            market_db.finish_run(connection, run_id, "ok" if not problems else "partial", 0, problems)
    with engine.connect() as connection:
        from sqlalchemy import func, select

        table = market_db.events
        for category, count, first, last in connection.execute(select(table.c.category, func.count(), func.min(table.c.event_date), func.max(table.c.event_date)).group_by(table.c.category)):
            print(f"  {category:<9} {count:>4} events  {first} to {last}")


if __name__ == "__main__":
    main()
