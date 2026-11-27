"""Every page and the widgets on it. The side rail and the routes come from this list, so a new page or widget
placement is a change here only."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class WidgetPlacement:
    widget_id: str
    size: str = "half"  # third, half, two-thirds or full (of the page width)


@dataclass(frozen=True)
class Page:
    path: str
    name: str
    description: str
    icon: str  # file in assets/icons, without .svg
    colour: str  # the page's accent: rail marker, header bar
    widgets: list[WidgetPlacement] = field(default_factory=list)


PAGES = [
    Page(
        "/",
        "Book",
        "The demo account: PnL, open positions and trade history. Read from IG until the ledger exists.",
        icon="book",
        colour="#34c3a0",
        widgets=[
            WidgetPlacement("account_summary", "full"),
            WidgetPlacement("open_positions", "full"),
            WidgetPlacement("pnl_chart", "two-thirds"),
            WidgetPlacement("pnl_breakdown", "third"),
            WidgetPlacement("trade_history", "full"),
        ],
    ),
    Page(
        "/analysis",
        "Analysis",
        "The US 500: price, volatility and today's forecast, the option smile, positioning and the data behind it.",
        icon="analysis",
        colour="#5b8def",
        widgets=[
            WidgetPlacement("vol_forecast", "third"),
            WidgetPlacement("price_chart", "two-thirds"),
            WidgetPlacement("volatility_chart", "full"),
            WidgetPlacement("option_smile", "two-thirds"),
            WidgetPlacement("sentiment", "third"),
            WidgetPlacement("data_status", "full"),
        ],
    ),
]

PAGES_BY_PATH = {page.path: page for page in PAGES}
