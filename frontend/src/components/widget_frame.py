"""The panel every widget sits in: title, its controls, and a body that loads (with its own spinner) via the registry."""

from dash import dcc, html

from widgets.registry import WIDGETS, component_id


def widget_frame(widget_id: str, instance_id: str, size: str = "half"):
    widget = WIDGETS[widget_id]
    controls = [
        dcc.Dropdown(id=component_id("control", widget_id, instance_id, param=control.name), options=control.options, value=control.default, clearable=False, searchable=False, className="wb-control")
        for control in widget.controls
    ]
    return html.Section(
        [
            html.Header([html.H2(widget.title, className="wb-widget-title"), html.Div(controls, className="wb-widget-controls")], className="wb-widget-header"),
            dcc.Store(id=component_id("trigger", widget_id, instance_id), data=0),
            dcc.Loading(html.Div(id=component_id("body", widget_id, instance_id), className="wb-widget-body"), type="dot", color="#7fb2ff", delay_show=250),
        ],
        className=f"wb-widget wb-widget--{size}",
    )
