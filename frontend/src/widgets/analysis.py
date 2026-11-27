"""The Analysis page's widgets: vol forecast, price, volatility, the option smile, sentiment and data status."""

import json
from datetime import date, datetime

import plotly.graph_objects as go
from dash import html

import api
from components.charts import SERIES_COLOURS, TEXT_MUTED, chart, style_figure
from components.display import empty, number, stat, table
from widgets.registry import Control, Widget, register

PERIOD = Control("period", ["6M", "1Y", "3Y", "5Y", "ALL"], "1Y")
SMILE_EXPIRIES = 3  # nearest expiries drawn on the smile


def load_vol_forecast(_params):
    forecast = api.volatility("6M")["forecast"]
    return html.Div(
        [
            html.Div([html.Span(f"{forecast['next_day']:.1f}"), html.Span("% next day", className="wb-forecast-unit")], className="wb-forecast-main"),
            html.Div(f"80% range {forecast['next_day_low']:.1f}% to {forecast['next_day_high']:.1f}% · as of {forecast['as_of']} · {forecast['model']}", className="wb-forecast-range"),
            html.Div(
                [
                    stat("Next week", f"{forecast['next_week']:.1f}%", "annualised"),
                    stat("1-day move, 1 sd", f"{forecast['next_day_move_points']:,.0f} pts", "for stop distances"),
                    stat("VIX", f"{forecast['vix']:.1f}", "30-day implied"),
                    stat("EWMA baseline", f"{forecast['ewma_next_day']:.1f}%", "what HAR+VIX beat"),
                ],
                className="wb-forecast-grid",
            ),
        ]
    )


def load_price_chart(params):
    price = api.price(params.get("period", "1Y"))
    latest = price["latest"]
    figure = go.Figure(
        go.Candlestick(x=price["dates"], open=price["open"], high=price["high"], low=price["low"], close=price["close"], name="US 500", increasing_line_color="#34c3a0", decreasing_line_color="#ef6f6c", increasing_fillcolor="#34c3a0", decreasing_fillcolor="#ef6f6c")
    )
    figure.update_layout(xaxis_rangeslider_visible=False)
    figure.update_xaxes(rangebreaks=[{"bounds": ["sat", "mon"]}])
    style_figure(figure, y_title="index points", height=330, show_legend=False)
    caption = html.P(f"Last close {latest['close']:,.2f} ({latest['change_percent']:+.2f}%) on {latest['date']}. NYSE sessions only; IG's mid prices." if latest else "", className="wb-widget-note")
    return html.Div([chart(figure), caption])


def load_volatility_chart(params):
    vol = api.volatility(params.get("period", "1Y"))
    figure = go.Figure()
    figure.add_scatter(x=vol["dates"], y=vol["realised_21d"], name="Realised, 21-day", line={"color": "#e6edf6", "width": 2}, hovertemplate="%{y:.1f}%<extra>Realised 21d</extra>")
    figure.add_scatter(x=vol["dates"], y=vol["vix"], name="VIX (30-day implied)", line={"color": SERIES_COLOURS[0], "width": 1.6}, hovertemplate="%{y:.1f}<extra>VIX</extra>")
    figure.add_scatter(x=vol["dates"], y=vol["vix9d"], name="VIX9D", line={"color": SERIES_COLOURS[1], "width": 1, "dash": "dot"}, hovertemplate="%{y:.1f}<extra>VIX9D</extra>")
    figure.add_scatter(x=vol["dates"], y=vol["vix3m"], name="VIX3M", line={"color": SERIES_COLOURS[2], "width": 1, "dash": "dot"}, hovertemplate="%{y:.1f}<extra>VIX3M</extra>")
    forecast = vol["forecast"]
    figure.add_scatter(x=[vol["dates"][-1]], y=[forecast["next_day"]], mode="markers", name="Next-day forecast", marker={"color": SERIES_COLOURS[3], "size": 10, "symbol": "diamond"}, error_y={"type": "data", "symmetric": False, "array": [forecast["next_day_high"] - forecast["next_day"]], "arrayminus": [forecast["next_day"] - forecast["next_day_low"]], "color": SERIES_COLOURS[3]}, hovertemplate="%{y:.1f}%<extra>Forecast</extra>")
    note = html.P("Implied vol above realised is the usual state (the variance risk premium); VIX9D above VIX3M (an inverted term structure) marks stress.", className="wb-widget-note")
    return html.Div([chart(style_figure(figure, y_title="annualised vol, %", height=340)), note])


def load_option_smile(_params):
    nearest = api.options()
    if not nearest["expiries"]:
        return empty("No option snapshot yet", "The daily collector stores US 500 option quotes; run it during US hours.")
    figure = go.Figure()
    rows = []
    for slot, expiry in enumerate(nearest["expiries"][:SMILE_EXPIRIES]):
        chain = nearest if expiry["label"] == nearest["expiry"] else api.options(expiry["label"])
        smile = [row for row in chain["strikes"] if row["implied_vol"] is not None]
        days = (date.fromisoformat(expiry["date"]) - datetime.fromisoformat(chain["taken_at"]).date()).days
        figure.add_scatter(x=[row["strike"] for row in smile], y=[row["implied_vol"] for row in smile], mode="lines+markers", name=f"{expiry['label']} ({days}d)", line={"color": SERIES_COLOURS[slot], "width": 2}, marker={"size": 5}, hovertemplate="strike %{x:,.0f}: %{y:.1f}%<extra>" + expiry["label"] + "</extra>")
        at_the_money = min(smile, key=lambda row: abs(row["strike"] - chain["forward"]), default=None)
        if at_the_money:
            rows.append([expiry["label"], f"{days}", number(chain["forward"]), f"{at_the_money['implied_vol']:.1f}%", number(at_the_money["call_mid"]), number(at_the_money["put_mid"])])
    figure.add_vline(x=nearest["spot"], line={"color": TEXT_MUTED, "width": 1, "dash": "dash"})
    style_figure(figure, y_title="implied vol, %", height=300)
    figure.update_layout(hovermode="closest")
    note = html.P(f"Snapshot {nearest['taken_at']} UTC, US 500 at {nearest['spot']:,.2f} (dashed). Out-of-the-money options, Black-76 with the forward from put-call parity; approximate.", className="wb-widget-note")
    return html.Div([chart(figure), table(["Expiry", "Days", "Forward", "ATM vol", "ATM call", "ATM put"], rows, numeric={1, 2, 3, 4, 5}), note])


def load_sentiment(_params):
    markets = api.sentiment()["markets"]
    if not markets:
        return empty("No sentiment yet", "The daily collector records IG client positioning each day.")
    names = {"US500": "US 500", "VOLIN": "VIX"}
    latest = [stat(names.get(market_id, market_id), f"{series['long_percent'][-1]:.0f}% long", f"{len(series['times'])} reading{'s' if len(series['times']) != 1 else ''} so far") for market_id, series in markets.items()]
    note = html.P("Used contrarian at extremes, once months of history exist (the positioning model).", className="wb-widget-note")
    if max(len(series["times"]) for series in markets.values()) < 2:
        # one reading draws as a lone dot on a meaningless time axis; the line appears from the second day
        return html.Div([html.Div(latest, className="wb-stat-row"), html.P("The history chart appears after the second daily reading.", className="wb-widget-note"), note])

    figure = go.Figure()
    for slot, (market_id, series) in enumerate(markets.items()):
        figure.add_scatter(x=series["times"], y=series["long_percent"], name=names.get(market_id, market_id), mode="lines+markers", line={"color": SERIES_COLOURS[slot]}, hovertemplate="%{y:.0f}% long<extra>" + names.get(market_id, market_id) + "</extra>")
    figure.add_hline(y=50, line={"color": TEXT_MUTED, "width": 1, "dash": "dot"})
    style_figure(figure, y_title="% of IG clients long", height=230)
    figure.update_xaxes(type="date", tickformat="%d %b")
    return html.Div([html.Div(latest, className="wb-stat-row"), chart(figure), note])


def load_data_status(_params):
    status = api.data_status()
    run_rows = [
        [str(run["run_id"]), run["kind"], html.Span(run["status"], className=f"wb-pill wb-pill--{run['status']}"), run["started_at"].replace("T", " "), str(run["request_count"]), _problems(run["notes"])]
        for run in status["runs"]
    ]
    panel = status["panel"]
    panel_rows = [[row["market"], row["asset_class"], f"{row['days']:,}", row["earliest"] or "-", row["latest"] or "-", "complete" if row["complete"] else ""] for row in panel]
    summary = html.P(f"US 500 bars to {status['us500_latest']}. Panel backfill: {status['panel_complete']} of {len(panel)} markets complete (one weekly run fills about three).", className="wb-widget-note")
    return html.Div(
        [
            html.Div(
                [
                    html.Div([html.H3("Recent runs", className="wb-widget-title"), table(["Run", "Kind", "Status", "Started (UTC)", "IG requests", "Notes"], run_rows, numeric={0, 4}, wrap={5})], style={"flex": "3 1 520px", "minWidth": 0}),
                    html.Div([html.H3("Panel backfill", className="wb-widget-title"), table(["Market", "Class", "Days", "From", "To", ""], panel_rows, numeric={2})], style={"flex": "2 1 420px", "minWidth": 0}),
                ],
                style={"display": "flex", "gap": "24px", "flexWrap": "wrap"},
            ),
            summary,
        ]
    )


def _problems(notes: str | None) -> str:
    if not notes:
        return ""
    problems = [problem.splitlines()[0][:160] for problem in json.loads(notes)]  # first line only: database errors carry whole statements
    return problems[0] if len(problems) == 1 else f"{problems[0]} (+{len(problems) - 1} more)"


register(Widget("vol_forecast", "Volatility forecast", load_vol_forecast))
register(Widget("price_chart", "US 500", load_price_chart, controls=[PERIOD]))
register(Widget("volatility_chart", "Realised vs implied volatility", load_volatility_chart, controls=[PERIOD]))
register(Widget("option_smile", "Option smile, nearest expiries", load_option_smile))
register(Widget("sentiment", "IG client sentiment", load_sentiment))
register(Widget("data_status", "Data collection", load_data_status))
