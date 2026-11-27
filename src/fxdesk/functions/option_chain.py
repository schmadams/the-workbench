"""US 500 options as IG lists them: reading an option epic, and choosing which strikes to snapshot.

IG's US 500 option epics look like OP.D.SPX5.7250C.IP: the series (SPX5 here, a monthly; SPXWEEK weekly; SPXEOM and
SPXEMO end-of-month), the strike, and C or P. A search for "US 500 <strike>" returns that strike for every listed expiry,
so one search per strike covers the whole term structure.
"""

import math
import re
from dataclasses import dataclass

US500_OPTION_EPIC = re.compile(r"^OP\.D\.(SPX[A-Z0-9]*)\.(\d+)([CP])\.IP$")

STRIKE_STEP = 50  # points between the strikes we snapshot
STRIKE_RANGE = 0.05  # either side of spot, as a fraction


@dataclass(frozen=True)
class OptionEpic:
    epic: str
    series: str
    strike: float
    option_type: str  # CALL or PUT


def parse_option_epic(epic: str) -> OptionEpic | None:
    match = US500_OPTION_EPIC.match(epic)
    if not match:
        return None
    series, strike_text, call_or_put = match.groups()
    return OptionEpic(epic=epic, series=series, strike=float(strike_text), option_type="CALL" if call_or_put == "C" else "PUT")


def strikes_around(spot: float, step: int = STRIKE_STEP, range_fraction: float = STRIKE_RANGE) -> list[int]:
    """Every step-point strike within range_fraction of spot, e.g. 6900 to 7600 around 7260."""
    lowest = math.ceil(spot * (1 - range_fraction) / step) * step
    highest = math.floor(spot * (1 + range_fraction) / step) * step
    return list(range(lowest, highest + step, step))


def quote_rows_from_search(results: list[dict], strike: int) -> list[dict]:
    """The option quotes for one strike from a market search; anything else the search matched is ignored."""
    rows = []
    for result in results:
        option = parse_option_epic(result.get("epic", ""))
        if option is None or option.strike != strike:
            continue
        rows.append({"epic": option.epic, "series": option.series, "expiry": result.get("expiry", ""), "strike": option.strike, "option_type": option.option_type, "bid": result.get("bid"), "offer": result.get("offer")})
    return rows
