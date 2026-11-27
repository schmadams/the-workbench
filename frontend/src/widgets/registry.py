"""The widget registry: each widget is defined once, by an id, a title and a load(params) function returning its body.

Registering a widget wires up one pattern-matching callback, so every copy of it on a page loads on its own, shows its
own spinner, reloads when its controls change, and (if refresh=True) reloads on the app's refresh timer.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from dash import ALL, MATCH, Input, Output, callback, html

from api import ApiError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Control:
    """A dropdown in the widget's header."""

    name: str
    options: list[str]
    default: str


@dataclass(frozen=True)
class Widget:
    widget_id: str
    title: str
    load: Callable[[dict], Any]
    controls: list[Control] = field(default_factory=list)
    refresh: bool = False  # reload on the app's timer (the Book's live figures)


WIDGETS: dict[str, Widget] = {}


def component_id(role: str, widget_id: str, instance_id: str, **extra) -> dict:
    return {"type": f"wb-widget-{role}", "widget": widget_id, "instance": instance_id, **extra}


def register(widget: Widget) -> Widget:
    if widget.widget_id in WIDGETS:
        raise ValueError(f"Duplicate widget id: {widget.widget_id}")
    WIDGETS[widget.widget_id] = widget
    _register_callback(widget)
    return widget


def error_message(text: str):
    return html.Div(text, className="wb-widget-error")


def _register_callback(widget: Widget) -> None:
    inputs = [Input(component_id("trigger", widget.widget_id, MATCH), "data"), Input(component_id("control", widget.widget_id, MATCH, param=ALL), "value")]
    if widget.refresh:
        inputs.append(Input("wb-refresh", "n_intervals"))

    @callback(Output(component_id("body", widget.widget_id, MATCH), "children"), *inputs)
    def load_body(_trigger, control_values, *_refresh):
        params = {control.name: value for control, value in zip(widget.controls, control_values or [])}
        try:
            return widget.load(params)
        except ApiError as error:
            return error_message(str(error))
        except Exception:  # noqa: BLE001 - a broken widget must not take the page down with it
            logger.exception("Widget %s failed", widget.widget_id)
            return error_message("This widget hit an error; the details are in the website's log.")
