"""Shared Plotly styling, so every chart matches the dark panels (--wb-panel in theme.css).

Hairline dotted gridlines, no axis lines, muted tick labels, a crosshair on hover and one unified hover card.
Traces take colours from SERIES_COLOURS by fixed slot, never by rank, so a series keeps its colour everywhere.
"""

import plotly.graph_objects as go
from dash import dcc

SERIES_COLOURS = ["#5b8def", "#f2994a", "#34c3a0", "#e8c547", "#d16ba5", "#56b4e9", "#9b87f5", "#ef6f6c"]
UP_COLOUR = "#34c3a0"
DOWN_COLOUR = "#ef6f6c"

PANEL_COLOUR = "#121d31"
TEXT = "#e6edf6"
TEXT_MUTED = "#93a3b8"
TEXT_FAINT = "#64748b"
GRID = "rgba(148, 163, 184, 0.13)"
FONT = "Inter, system-ui, -apple-system, Segoe UI, sans-serif"


def style_figure(figure: go.Figure, y_title: str = "", height: int = 340, show_legend: bool = True) -> go.Figure:
    figure.update_layout(
        paper_bgcolor=PANEL_COLOUR,
        plot_bgcolor=PANEL_COLOUR,
        font={"family": FONT, "size": 13, "color": TEXT},
        margin={"l": 60, "r": 16, "t": 10, "b": 36},
        height=height,
        hovermode="x unified",
        hoverlabel={"bgcolor": "rgba(8, 14, 26, 0.95)", "bordercolor": "rgba(127, 178, 255, 0.35)", "font": {"family": FONT, "size": 13, "color": TEXT}},
        showlegend=show_legend,
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0, "font": {"color": TEXT_MUTED, "size": 12}, "bgcolor": "rgba(0,0,0,0)"},
        colorway=SERIES_COLOURS,
        modebar={"bgcolor": "rgba(0,0,0,0)", "color": TEXT_FAINT, "activecolor": TEXT},
    )
    figure.update_xaxes(showgrid=False, showline=False, zeroline=False, tickfont={"color": TEXT_MUTED, "size": 12}, showspikes=True, spikemode="across", spikesnap="cursor", spikethickness=1, spikedash="dot", spikecolor="rgba(203, 213, 225, 0.45)")
    figure.update_yaxes(title={"text": y_title, "font": {"color": TEXT_FAINT, "size": 12}}, showline=False, gridcolor=GRID, griddash="dot", zeroline=False, tickfont={"color": TEXT_MUTED, "size": 12}, separatethousands=True)
    return figure


def chart(figure: go.Figure) -> dcc.Graph:
    return dcc.Graph(figure=figure, config={"displaylogo": False, "responsive": True, "modeBarButtonsToRemove": ["lasso2d", "select2d", "autoScale2d"]}, className="wb-chart")
