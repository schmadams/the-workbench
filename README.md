# the-workbench

A US 500 daily-funded spread bet book on IG, with Claude making position decisions at one or two scheduled reviews a day. Statistical models do the quantitative work, Claude weighs them against the calendar and context, and a rules-based risk layer has the final say before anything reaches IG.

Everything runs on the IG demo account until about three months of paper trading has been judged against a mechanical benchmark.

## Layout

| Path | Purpose |
| --- | --- |
| `src/fxdesk/functions/` | IG client, market data store, collector and backfills, vol models, check scripts |
| `src/fxdesk/tests/` | Tests for the package, against a faked IG |
| `backend/` | FastAPI: the website's only source of numbers (`/docs` lists every endpoint) |
| `frontend/src/` | Dash website: `site_map.py` lists the pages and their widgets, `widgets/` holds the widgets |
| `tests/` | Tests for the API and the website |
| `docs/` | Design documents, e.g. the advanced model spec |
| `data/` | SQLite files and reports (git-ignored) |

## Running it

From the repo root in PowerShell. Commands use `python -m` because Windows Application Control blocks the launchers in `.venv\Scripts`.

```powershell
uv sync
uv run python -m invoke dev-all      # API on :8000, website on http://localhost:8050
uv run python -m pytest -q           # tests
uv run python -m invoke --list       # every task
```

Data jobs (read-only against IG):

```powershell
uv run python -m fxdesk.functions.collector         # daily, before the US close (15:45 New York time)
uv run python -m fxdesk.functions.panel_backfill    # weekly, until the panel is complete
uv run python -m fxdesk.functions.vol_evaluation    # walk-forward vol model report, to data/reports/
```

## Safety

- Credentials live only in `~/.env`, never in the repo. Live orders need both `IG_ENVIRONMENT=LIVE` and `ALLOW_LIVE_TRADING=true`.
- The website and API are local only (127.0.0.1) and have no sign-in yet.
