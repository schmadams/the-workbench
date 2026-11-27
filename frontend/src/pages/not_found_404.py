import dash
from dash import dcc, html

dash.register_page(__name__, path="/404", title="Not found · The Workbench")


def layout(**_query_params):
    return html.Div([html.H1("Page not found", className="wb-page-title"), html.P(["There's nothing here. ", dcc.Link("Back to the Book", href="/")], className="wb-page-subtitle")], className="wb-page")
