"""Registers a route for every page in the site map."""

from functools import partial

import dash

from layouts.page_chrome import page_layout
from site_map import PAGES

for order, page in enumerate(PAGES):
    dash.register_page(f"wb_page_{order}", path=page.path, name=page.name, title=f"{page.name} · The Workbench", order=order, layout=partial(page_layout, page))
