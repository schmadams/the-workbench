"""The Workbench website: a Dash app that gets every number from the API (api.py), never from the database.

    uv run python frontend/src/app.py        http://localhost:8050 (the API must be running: uv run python -m invoke dev-all)

Served by waitress; DASH_DEBUG=true switches to Dash's debug server (hot reload, error overlay).
Local only for now: no sign-in, and it listens on 127.0.0.1 only.
"""

import logging
import os

import dash
from dash import dcc, html

from config import APP_TITLE, REFRESH_SECONDS
from layouts.sidebar import build_sidebar
from widgets import load_all_widgets

logging.getLogger("werkzeug").setLevel(logging.ERROR)

# register every widget and its callback before Dash imports the pages that place them
load_all_widgets()

app = dash.Dash(
    __name__,
    use_pages=True,
    suppress_callback_exceptions=True,  # widget callbacks target components that exist on one page only
    title=APP_TITLE,
    update_title=None,
    meta_tags=[{"name": "viewport", "content": "width=device-width, initial-scale=1"}, {"name": "theme-color", "content": "#070d18"}],
)
server = app.server

app.layout = html.Div(
    [
        dcc.Location(id="wb-url"),
        dcc.Interval(id="wb-refresh", interval=REFRESH_SECONDS * 1000),
        build_sidebar(),
        html.Main(dash.page_container, className="wb-main"),
    ],
    className="wb-shell",
)

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8050"))
    if os.environ.get("DASH_DEBUG", "false").lower() == "true":
        app.run(debug=True, port=port)
    else:
        # waitress rather than Dash's built-in server, which cut large scripts (Plotly, 4.8 MB) short on this machine
        from waitress import serve

        print(f"The Workbench website: http://localhost:{port}")
        serve(server, host="127.0.0.1", port=port, threads=8)
