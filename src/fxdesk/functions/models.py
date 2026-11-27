"""Typed versions of the IG replies the system reads: positions, price bars and client sentiment.

IG quotes spread bets in points, with size in £ per point, so PnL in £ is points moved times size.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

Direction = Literal["BUY", "SELL"]


@dataclass(frozen=True)
class Position:
    deal_id: str
    epic: str
    instrument_name: str
    direction: Direction
    size: float  # £ per point
    open_level: float
    bid: float | None
    offer: float | None
    stop_level: float | None
    limit_level: float | None
    market_status: str
    created_utc: datetime | None

    @classmethod
    def from_ig(cls, item: dict) -> "Position":
        position = item["position"]
        market = item["market"]
        created = position.get("createdDateUTC")
        return cls(
            deal_id=position["dealId"],
            epic=market["epic"],
            instrument_name=market.get("instrumentName", ""),
            direction=position["direction"],
            size=float(position["size"]),
            open_level=float(position["level"]),
            bid=market.get("bid"),
            offer=market.get("offer"),
            stop_level=position.get("stopLevel"),
            limit_level=position.get("limitLevel"),
            market_status=market.get("marketStatus", ""),
            created_utc=datetime.fromisoformat(created) if created else None,
        )

    @property
    def close_level(self) -> float | None:
        # a long closes by selling at the bid, a short by buying at the offer
        return self.bid if self.direction == "BUY" else self.offer

    @property
    def unrealised_pnl(self) -> float | None:
        if self.close_level is None:
            return None
        points_moved = self.close_level - self.open_level if self.direction == "BUY" else self.open_level - self.close_level
        return points_moved * self.size


@dataclass(frozen=True)
class PriceBar:
    time_utc: datetime
    time_local: datetime  # IG's own label, in the account's time zone (UK); a daily bar's date comes from this
    open_bid: float | None
    open_ask: float | None
    high_bid: float | None
    high_ask: float | None
    low_bid: float | None
    low_ask: float | None
    close_bid: float | None
    close_ask: float | None
    volume: float | None

    @classmethod
    def from_ig(cls, item: dict) -> "PriceBar":
        # snapshotTime is UK time, "2026/11/26 00:00:00"; snapshotTimeUTC, "2026-11-26T00:00:00", is missing on older replies.
        # In British summer time a daily bar's UTC stamp falls on the evening before, so dates must come from snapshotTime
        time_local = datetime.fromisoformat(item["snapshotTime"].replace("/", "-"))
        time_utc = datetime.fromisoformat(item["snapshotTimeUTC"]) if item.get("snapshotTimeUTC") else time_local
        return cls(
            time_utc=time_utc,
            time_local=time_local,
            open_bid=item["openPrice"].get("bid"),
            open_ask=item["openPrice"].get("ask"),
            high_bid=item["highPrice"].get("bid"),
            high_ask=item["highPrice"].get("ask"),
            low_bid=item["lowPrice"].get("bid"),
            low_ask=item["lowPrice"].get("ask"),
            close_bid=item["closePrice"].get("bid"),
            close_ask=item["closePrice"].get("ask"),
            volume=item.get("lastTradedVolume"),
        )

    @property
    def close_mid(self) -> float | None:
        if self.close_bid is None or self.close_ask is None:
            return None
        return (self.close_bid + self.close_ask) / 2

    @property
    def close_spread(self) -> float | None:
        if self.close_bid is None or self.close_ask is None:
            return None
        return self.close_ask - self.close_bid


@dataclass(frozen=True)
class PriceHistory:
    epic: str
    resolution: str
    bars: tuple[PriceBar, ...]
    remaining_allowance: int | None  # historical data points left this week
    allowance_expiry_seconds: int | None  # until the weekly allowance resets

    @classmethod
    def from_ig(cls, epic: str, resolution: str, payload: dict) -> "PriceHistory":
        allowance = payload.get("metadata", {}).get("allowance", {})
        return cls(
            epic=epic,
            resolution=resolution,
            bars=tuple(PriceBar.from_ig(item) for item in payload.get("prices", [])),
            remaining_allowance=allowance.get("remainingAllowance"),
            allowance_expiry_seconds=allowance.get("allowanceExpiry"),
        )


CASH_TRANSACTION_TYPES = {"DEPO", "WITH"}  # money in and out: not profit or loss


@dataclass(frozen=True)
class Transaction:
    """One line of IG's transaction history. IG sends amounts as text like "£-12.50" or "£10,000.00"."""

    time_utc: datetime
    transaction_type: str  # DEAL (a closed trade), DEPO, WITH, or charges and adjustments such as funding
    instrument_name: str
    reference: str
    size: str  # signed £ per point as text, "-" for cash lines
    open_level: float | None
    close_level: float | None
    amount: float  # £, signed

    @classmethod
    def from_ig(cls, item: dict) -> "Transaction":
        return cls(
            time_utc=datetime.fromisoformat(item["dateUtc"]),
            transaction_type=item.get("transactionType", ""),
            instrument_name=item.get("instrumentName", ""),
            reference=item.get("reference", ""),
            size=item.get("size", "-"),
            open_level=_level(item.get("openLevel")),
            close_level=_level(item.get("closeLevel")),
            amount=parse_money(item.get("profitAndLoss", "0")),
        )

    @property
    def is_cash(self) -> bool:
        return self.transaction_type in CASH_TRANSACTION_TYPES


def parse_money(text: str) -> float:
    # keep digits, the decimal point and a minus sign wherever IG puts it ("£-12.50" or "-£12.50")
    cleaned = "".join(character for character in text if character.isdigit() or character == ".")
    if not cleaned:
        return 0.0
    return -float(cleaned) if "-" in text else float(cleaned)


def _level(text) -> float | None:
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class SentimentReading:
    market_id: str
    long_percent: float
    short_percent: float

    @classmethod
    def from_ig(cls, payload: dict) -> "SentimentReading":
        return cls(market_id=payload["marketId"], long_percent=float(payload["longPositionPercentage"]), short_percent=float(payload["shortPositionPercentage"]))
