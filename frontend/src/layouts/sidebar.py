"""The side rail: an icon strip that widens on hover (or keyboard focus) to show the page names. Built from site_map.PAGES;
one callback marks the current page."""

import dash
from dash import ALL, Input, Output, State, callback, dcc, html

from config import APP_TITLE
from site_map import PAGES


def icon(name: str, class_name: str = "wb-icon"):
    # drawn as a mask, so the icon takes the text colour and follows the active state
    url = f"url({dash.get_asset_url(f'icons/{name}.svg')})"
    return html.Span(className=class_name, style={"maskImage": url, "WebkitMaskImage": url})


def build_sidebar():
    items = [
        dcc.Link([icon(page.icon), html.Span(page.name, className="wb-nav-label")], href=page.path, id={"type": "wb-nav", "path": page.path}, className="wb-nav-item", title=page.name, style={"--page-colour": page.colour})
        for page in PAGES
    ]
    return html.Nav(
        [
            dcc.Link([html.Img(src=dash.get_asset_url("icons/logo.svg"), className="wb-brand-mark", alt=""), html.Span(APP_TITLE, className="wb-nav-label wb-brand-label")], href="/", className="wb-brand", title=APP_TITLE),
            html.Div(items, className="wb-nav-items"),
            html.Div([html.Span("DEMO", className="wb-env-badge"), html.Span("IG demo account", className="wb-nav-label wb-env-label")], className="wb-env", title="Everything runs against IG's demo account"),
        ],
        className="wb-sidebar",
    )


@callback(Output({"type": "wb-nav", "path": ALL}, "className"), Input("wb-url", "pathname"), State({"type": "wb-nav", "path": ALL}, "id"))
def mark_current_page(pathname, item_ids):
    pathname = (pathname or "/").rstrip("/") or "/"
    return ["wb-nav-item wb-nav-item--active" if item["path"] == pathname else "wb-nav-item" for item in item_ids]
