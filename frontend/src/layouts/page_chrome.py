"""A page's frame: header with the page colour bar, then its widgets in a 12-column grid (from the site map)."""

from dash import html

from components.widget_frame import widget_frame
from site_map import Page


def page_layout(page: Page):
    slug = page.path.strip("/") or "book"
    return html.Div(
        [
            html.Header([html.H1(page.name, className="wb-page-title"), html.P(page.description, className="wb-page-subtitle")], className="wb-page-header"),
            html.Div([widget_frame(placement.widget_id, f"{slug}-{index}", placement.size) for index, placement in enumerate(page.widgets)], className="wb-widget-grid"),
        ],
        className="wb-page",
        style={"--page-colour": page.colour},
    )
