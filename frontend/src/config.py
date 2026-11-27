"""Website settings. The API address can be overridden with WORKBENCH_API_URL (e.g. on Railway later)."""

import os

APP_TITLE = "The Workbench"
API_BASE_URL = os.environ.get("WORKBENCH_API_URL", "http://localhost:8000").rstrip("/")
API_TIMEOUT_SECONDS = 30
REFRESH_SECONDS = 60  # how often the Book's widgets reload while the page is open
