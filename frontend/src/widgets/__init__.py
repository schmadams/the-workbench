"""Importing a widget module registers its widgets; load_all_widgets() imports every module in this folder."""

import importlib
import pkgutil


def load_all_widgets() -> None:
    for module_info in pkgutil.iter_modules(__path__):
        if module_info.name != "registry":
            importlib.import_module(f"{__name__}.{module_info.name}")
