"""The Book page's widgets: account, open positions, PnL and trade history. Live figures reload every minute."""

from datetime import datetime

import plotly.graph_objects as go
from dash import html

import api
from components.charts import DOWN_COLOUR, UP_COLOUR, chart, style_figure
from components.display import empty, money, number, stat, stat_row, table, tone
from widgets.registry import Control, Widget, register

HISTORY_PERIODS = {"1M": 31, "3M": 92, "1Y": 365, "3Y": 1095}


def _when(iso_text: str | None) -> str:
    return datetime.fromisoformat(iso_text).strftime("%d %b %Y %H:%M") if iso_text else "-"


def load_account_summary(_params):
    account = api.account()
    positions = api.positions()
    pnl = api.pnl(365)
    unrealised = sum(position["pnl"] or 0.0 for position in positions)
    return stat_row(
        [
            stat("Balance", money(account["balance"]), f"{account['environment']} · {account['account_id']}"),
            stat("Unrealised PnL", money(unrealised, signed=True), f"{len(positions)} open position{'s' if len(positions) != 1 else ''}", tone(unrealised)),
            stat("Realised PnL, 12 months", money(pnl["realised_total"], signed=True), "after funding and charges", tone(pnl["realised_total"])),
            stat("Available to trade", money(account["available"]), f"margin in use {money(account['deposit'])}"),
        ]
    )


def load_open_positions(_params):
    positions = api.positions()
    if not positions:
        return empty("No open positions", "Positions appear here once the decision engine (phase 6) or a manual demo trade opens one.")
    rows = []
    for position in positions:
        stop_distance = abs(position["current_level"] - position["stop_level"]) if position["stop_level"] and position["current_level"] else None
        rows.append(
            [
                position["market"],
                html.Span(position["direction"], className="wb-up" if position["direction"] == "BUY" else "wb-down"),
                f"£{position['size']:g}/pt",
                number(position["open_level"]),
                number(position["current_level"]),
                number(position["stop_level"]) + (f" ({stop_distance:,.1f} pts)" if stop_distance else ""),
                html.Span(money(position["pnl"], signed=True), className=tone(position["pnl"])),
                _when(position["opened_utc"]),
            ]
        )
    return table(["Market", "Side", "Size", "Opened at", "Now (close side)", "Stop", "PnL", "Opened (UTC)"], rows, numeric={3, 4, 5, 6})


def load_pnl_chart(params):
    pnl = api.pnl(HISTORY_PERIODS[params.get("period", "1Y")])
    if not pnl["days"]:
        return empty("No realised PnL yet", "The cumulative line starts with the first closed trade, funding charge or adjustment.")
    dates = [day["date"] for day in pnl["days"]]
    figure = go.Figure()
    figure.add_bar(x=dates, y=[day["pnl"] for day in pnl["days"]], name="Daily", marker_color=[UP_COLOUR if day["pnl"] >= 0 else DOWN_COLOUR for day in pnl["days"]], opacity=0.55, hovertemplate="£%{y:,.2f}<extra>Daily</extra>")
    figure.add_scatter(x=dates, y=[day["cumulative"] for day in pnl["days"]], name="Cumulative", mode="lines", line={"color": "#e6edf6", "width": 2}, hovertemplate="£%{y:,.2f}<extra>Cumulative</extra>")
    return chart(style_figure(figure, y_title="£", height=300))


def load_pnl_breakdown(params):
    pnl = api.pnl(HISTORY_PERIODS[params.get("period", "1Y")])
    return html.Div(
        [
            stat("Trading", money(pnl["trading"], signed=True), "closed deals", tone(pnl["trading"])),
            stat("Costs and adjustments", money(pnl["costs"], signed=True), "funding, dividends, charges", tone(pnl["costs"])),
            stat("Net realised", money(pnl["realised_total"], signed=True), "", tone(pnl["realised_total"])),
        ],
        className="wb-stat-row",
        style={"gridTemplateColumns": "1fr"},
    )


def load_trade_history(params):
    trades = api.trades(HISTORY_PERIODS[params.get("period", "1Y")])
    if not trades:
        return empty("No transactions", "Nothing in this period.")
    rows, row_classes = [], []
    for trade in trades:
        levels = ["-", "-"] if trade["is_cash"] else [number(trade["open_level"]), number(trade["close_level"])]  # IG puts a 0 close level on cash lines
        rows.append([_when(trade["time_utc"]), trade["type"], trade["market"], trade["size"], *levels, html.Span(money(trade["amount"], signed=True), className="" if trade["is_cash"] else tone(trade["amount"])), trade["reference"]])
        row_classes.append("wb-row-muted" if trade["is_cash"] else None)
    note = html.P("Deposits and withdrawals are greyed out and not counted as PnL.", className="wb-widget-note")
    return html.Div([table(["Time (UTC)", "Type", "Market", "Size", "Open", "Close", "Amount", "Reference"], rows, numeric={4, 5, 6}, row_classes=row_classes), note])


PERIOD = Control("period", list(HISTORY_PERIODS), "1Y")

register(Widget("account_summary", "Account", load_account_summary, refresh=True))
register(Widget("open_positions", "Open positions", load_open_positions, refresh=True))
register(Widget("pnl_chart", "Realised PnL", load_pnl_chart, controls=[PERIOD], refresh=True))
register(Widget("pnl_breakdown", "Where the PnL came from", load_pnl_breakdown, controls=[PERIOD], refresh=True))
register(Widget("trade_history", "Trade history", load_trade_history, controls=[PERIOD], refresh=True))
