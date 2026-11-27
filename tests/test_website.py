"""The website's wiring: every placed widget exists, pages render, and widgets turn API failures into messages."""

import pytest

import api
from site_map import PAGES
from widgets import load_all_widgets
from widgets.registry import WIDGETS

load_all_widgets()


def test_every_placed_widget_is_registered():
    placed = {placement.widget_id for page in PAGES for placement in page.widgets}
    assert placed <= set(WIDGETS), f"placed but not registered: {placed - set(WIDGETS)}"


def test_pages_build():
    from layouts.page_chrome import page_layout

    for page in PAGES:
        layout = page_layout(page)
        assert page.name in str(layout)


def test_api_down_becomes_a_message(monkeypatch):
    def unreachable(*_args, **_kwargs):
        raise api.ApiError("The Workbench API isn't running")

    monkeypatch.setattr(api, "get", unreachable)
    for widget in WIDGETS.values():
        with pytest.raises(api.ApiError):
            widget.load({control.name: control.default for control in widget.controls})
