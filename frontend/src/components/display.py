"""Small display pieces shared by widgets: stat tiles, tables, money and number formatting, empty states."""

from dash import html


def money(value: float | None, signed: bool = False) -> str:
    if value is None:
        return "-"
    sign = "+" if signed and value > 0 else "-" if value < 0 else ""
    return f"{sign}£{abs(value):,.2f}"


def number(value: float | None, digits: int = 2) -> str:
    return "-" if value is None else f"{value:,.{digits}f}"


def tone(value: float | None) -> str:
    """CSS modifier for a gain or a loss."""
    if value is None or value == 0:
        return ""
    return "wb-up" if value > 0 else "wb-down"


def stat(label: str, value: str, note: str = "", value_class: str = ""):
    return html.Div([html.Div(label, className="wb-stat-label"), html.Div(value, className=f"wb-stat-value {value_class}".strip()), html.Div(note, className="wb-stat-note") if note else None], className="wb-stat")


def stat_row(stats: list):
    return html.Div(stats, className="wb-stat-row")


def table(columns: list[str], rows: list[list], numeric: set[int] | None = None, row_classes: list[str] | None = None, wrap: set[int] | None = None):
    """columns: headers; rows: cell values (strings or components); numeric: right-aligned columns; wrap: columns whose text may wrap."""
    numeric, wrap = numeric or set(), wrap or set()

    def cell_class(index: int) -> str | None:
        classes = ("wb-num" if index in numeric else "") + (" wb-wrap" if index in wrap else "")
        return classes.strip() or None

    header = html.Thead(html.Tr([html.Th(name, className=cell_class(index)) for index, name in enumerate(columns)]))
    body_rows = []
    for row_index, row in enumerate(rows):
        cells = [html.Td(value, className=cell_class(index)) for index, value in enumerate(row)]
        body_rows.append(html.Tr(cells, className=(row_classes or [None] * len(rows))[row_index]))
    return html.Div(html.Table([header, html.Tbody(body_rows)], className="wb-table"), className="wb-table-wrap")


def empty(title: str, text: str):
    return html.Div([html.Div(title, className="wb-empty-title"), html.Div(text, className="wb-empty-text")], className="wb-empty")
