# the-workbench

An FX spot and options book on IG spread betting, with Claude making position decisions at a few scheduled reviews per day. Claude proposes target positions; a rules-based risk layer and an optional manual approval sit between every proposal and IG. The ledger is the system of record and is reconciled against IG after every action.

Everything runs on the IG demo account until a three-month paper-trading period has been judged against a mechanical benchmark.

## Layout

| Path | Purpose |
| --- | --- |
| `src/fxdesk/` | The package: IG client, ledger, execution, reconciliation, alerts |
| `scripts/` | Runnable checks and tools |
| `sql/` | Postgres schema for Supabase |
| `tests/` | Tests against a faked IG API |
| `data/` | Local Parquet store (git-ignored) |

## Setup

```bash
uv sync
cp .env.example .env    # add your own demo credentials
uv run pytest
```

## Safety

- Live orders need both `IG_ENVIRONMENT=LIVE` and `ALLOW_LIVE_TRADING=true`.
- Credentials live only in `.env`, which is never committed.