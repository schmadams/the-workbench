"""The market data store: one SQLite file (data/market.db) holding prices, sentiment, option quotes and events.

Two layers, as in the handover: raw_responses keeps every IG or Cboe reply untouched, and the other tables hold
the cleaned rows built from them, so a cleaning mistake can be fixed by rebuilding from the raw layer.
All times are UTC. The ledger (orders, fills, decisions) is a separate file and never shares a connection with this.

    uv run python -m fxdesk.functions.market_db      creates the file if needed and lists the tables
"""

import json
from datetime import UTC, date, datetime
from pathlib import Path

from sqlalchemy import (
    Column,
    Date,
    DateTime,
    Engine,
    Float,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    func,
    insert,
    inspect,
    select,
    update,
)
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Connection

metadata = MetaData()

INSERT_BATCH_ROWS = 1000

# One row per collector or backfill run, so the app can show what ran, when, and what went wrong
collector_runs = Table(
    "collector_runs",
    metadata,
    Column("run_id", Integer, primary_key=True),
    Column("kind", String, nullable=False),  # daily, backfill
    Column("started_at", DateTime, nullable=False),
    Column("finished_at", DateTime),
    Column("status", String, nullable=False),  # running, ok, partial, failed
    Column("request_count", Integer, nullable=False, default=0),
    Column("notes", Text),  # JSON list of problems, if any
)

# Every reply exactly as it came back
raw_responses = Table(
    "raw_responses",
    metadata,
    Column("raw_id", Integer, primary_key=True),
    Column("run_id", Integer, ForeignKey("collector_runs.run_id")),
    Column("fetched_at", DateTime, nullable=False),
    Column("source", String, nullable=False),  # IG, CBOE
    Column("endpoint", String, nullable=False),  # e.g. /prices/IX.D.SPTRD.DAILY.IP, or the Cboe CSV url
    Column("params", Text),  # JSON
    Column("status_code", Integer),
    Column("body", Text, nullable=False),
)

# One cleaned bar per instrument, US trading day and source. open/high/low/close are the mid for IG and the index
# level for Cboe; close_bid and close_ask (IG only) keep the closing spread for cost estimates
daily_bars = Table(
    "daily_bars",
    metadata,
    Column("instrument", String, primary_key=True),  # an IG epic, or CBOE:VIX
    Column("trading_date", Date, primary_key=True),
    Column("source", String, primary_key=True),
    Column("open", Float),
    Column("high", Float),
    Column("low", Float),
    Column("close", Float),
    Column("close_bid", Float),
    Column("close_ask", Float),
    Column("volume", Float),
    Column("bars_merged", Integer, nullable=False, default=1),  # 2 when IG's Sunday evening bar was folded into Monday
    Column("raw_id", Integer, ForeignKey("raw_responses.raw_id")),
    Column("updated_at", DateTime, nullable=False),
)

sentiment = Table(
    "sentiment",
    metadata,
    Column("sentiment_id", Integer, primary_key=True),
    Column("run_id", Integer, ForeignKey("collector_runs.run_id")),
    Column("market_id", String, nullable=False),  # IG's marketId, e.g. US500
    Column("taken_at", DateTime, nullable=False),
    Column("long_percent", Float, nullable=False),
    Column("short_percent", Float, nullable=False),
    UniqueConstraint("market_id", "taken_at"),
)

option_quotes = Table(
    "option_quotes",
    metadata,
    Column("quote_id", Integer, primary_key=True),
    Column("run_id", Integer, ForeignKey("collector_runs.run_id")),
    Column("taken_at", DateTime, nullable=False),
    Column("epic", String, nullable=False),  # e.g. OP.D.SPX5.7250C.IP
    Column("series", String, nullable=False),  # the epic's series: SPXWEEK, SPXEOM, SPXEMO, SPX1-5
    Column("expiry", String, nullable=False),  # as IG labels it: 27-NOV-26, DEC-26
    Column("strike", Float, nullable=False),
    Column("option_type", String, nullable=False),  # CALL, PUT
    Column("bid", Float),
    Column("offer", Float),
    Column("underlying_bid", Float),  # the US 500 at the same snapshot
    Column("underlying_offer", Float),
    UniqueConstraint("epic", "taken_at"),
)

# Where IG's history ran out for an instrument, so later backfill runs don't keep asking for years that don't exist
backfill_state = Table(
    "backfill_state",
    metadata,
    Column("instrument", String, primary_key=True),
    Column("history_exhausted_before", Date),  # IG returned nothing earlier than this
    Column("updated_at", DateTime, nullable=False),
)

events = Table(
    "events",
    metadata,
    Column("event_id", Integer, primary_key=True),
    Column("event_date", Date, nullable=False),
    Column("event_time", DateTime),  # UTC, when known
    Column("name", String, nullable=False),  # e.g. FOMC rate decision
    Column("category", String, nullable=False),  # FOMC, CPI, PAYROLLS, EARNINGS, OTHER
    Column("importance", Integer),  # 1 low to 3 high
    Column("source", String, nullable=False),  # FED, FRED, FAIRECONOMY
    Column("forecast", String),  # consensus, as the source writes it ("0.3%"), where it has one
    Column("previous", String),
    Column("updated_at", DateTime),
    UniqueConstraint("event_date", "name"),
)


# --- connection --------------------------------------------------------


def make_engine(db_path: Path) -> Engine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{db_path}")

    @event.listens_for(engine, "connect")
    def _sqlite_settings(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")  # the web app can read while the collector writes
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    metadata.create_all(engine)  # adds missing tables, never alters or drops existing ones
    _add_missing_columns(engine)
    return engine


def _add_missing_columns(engine: Engine) -> None:
    """Adds columns defined here but missing from an older file (create_all doesn't). Only nullable columns are ever
    added this way, so existing rows stay valid; nothing is renamed or dropped."""
    inspector = inspect(engine)
    with engine.begin() as connection:
        for table in metadata.sorted_tables:
            existing = {column["name"] for column in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name not in existing and column.nullable:
                    column_type = column.type.compile(dialect=engine.dialect)
                    connection.exec_driver_sql(f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {column_type}')


def utc_now() -> datetime:
    # stored naive, always UTC
    return datetime.now(UTC).replace(tzinfo=None)


# --- runs --------------------------------------------------------------


def start_run(connection: Connection, kind: str) -> int:
    result = connection.execute(insert(collector_runs).values(kind=kind, started_at=utc_now(), status="running", request_count=0))
    return result.inserted_primary_key[0]


def finish_run(connection: Connection, run_id: int, status: str, request_count: int, problems: list[str] | None = None) -> None:
    notes = json.dumps(problems) if problems else None
    connection.execute(update(collector_runs).where(collector_runs.c.run_id == run_id).values(finished_at=utc_now(), status=status, request_count=request_count, notes=notes))


# --- writes ------------------------------------------------------------


def save_raw(connection: Connection, source: str, endpoint: str, body: str, params: dict | None = None, status_code: int | None = None, run_id: int | None = None) -> int:
    values = {"run_id": run_id, "fetched_at": utc_now(), "source": source, "endpoint": endpoint, "params": json.dumps(params) if params else None, "status_code": status_code, "body": body}
    return connection.execute(insert(raw_responses).values(**values)).inserted_primary_key[0]


def upsert_daily_bars(connection: Connection, rows: list[dict]) -> int:
    """Insert or replace bars by (instrument, trading_date, source): a later pull of the same day wins."""
    if not rows:
        return 0
    stamped_rows = [{**row, "updated_at": utc_now()} for row in rows]
    key_columns = {"instrument", "trading_date", "source"}
    for batch in _batches(stamped_rows):
        statement = sqlite_insert(daily_bars).values(batch)
        statement = statement.on_conflict_do_update(index_elements=list(key_columns), set_={name: statement.excluded[name] for name in batch[0] if name not in key_columns})
        connection.execute(statement)
    return len(stamped_rows)


def _batches(rows: list[dict]) -> list[list[dict]]:
    # SQLite allows about 32,000 values per statement; 1,000 rows of ~13 columns stays well under
    return [rows[start:start + INSERT_BATCH_ROWS] for start in range(0, len(rows), INSERT_BATCH_ROWS)]


def save_sentiment(connection: Connection, market_id: str, long_percent: float, short_percent: float, taken_at: datetime | None = None, run_id: int | None = None) -> None:
    values = {"run_id": run_id, "market_id": market_id, "taken_at": taken_at or utc_now(), "long_percent": long_percent, "short_percent": short_percent}
    connection.execute(sqlite_insert(sentiment).values(**values).on_conflict_do_nothing())


def save_option_quotes(connection: Connection, rows: list[dict]) -> int:
    for batch in _batches(rows):
        connection.execute(sqlite_insert(option_quotes).values(batch).on_conflict_do_nothing())
    return len(rows)


def save_events(connection: Connection, rows: list[dict]) -> int:
    """Insert or update by (event_date, name): a later pull wins, so times and consensus figures stay current."""
    if not rows:
        return 0
    stamped_rows = [{"forecast": None, "previous": None, **row, "updated_at": utc_now()} for row in rows]
    for batch in _batches(stamped_rows):
        statement = sqlite_insert(events).values(batch)
        statement = statement.on_conflict_do_update(index_elements=["event_date", "name"], set_={name: statement.excluded[name] for name in batch[0] if name not in {"event_date", "name"}})
        connection.execute(statement)
    return len(stamped_rows)


# --- reads -------------------------------------------------------------


def latest_bar_date(connection: Connection, instrument: str, source: str) -> date | None:
    query = select(func.max(daily_bars.c.trading_date)).where(daily_bars.c.instrument == instrument, daily_bars.c.source == source)
    return connection.execute(query).scalar()


def bar_date_range(connection: Connection, instrument: str, source: str) -> tuple[date | None, date | None, int]:
    """(earliest, latest, number of days) stored for an instrument."""
    query = select(func.min(daily_bars.c.trading_date), func.max(daily_bars.c.trading_date), func.count()).where(daily_bars.c.instrument == instrument, daily_bars.c.source == source)
    return tuple(connection.execute(query).one())


def history_exhausted_before(connection: Connection, instrument: str) -> date | None:
    return connection.execute(select(backfill_state.c.history_exhausted_before).where(backfill_state.c.instrument == instrument)).scalar()


def mark_history_exhausted(connection: Connection, instrument: str, before: date) -> None:
    statement = sqlite_insert(backfill_state).values(instrument=instrument, history_exhausted_before=before, updated_at=utc_now())
    connection.execute(statement.on_conflict_do_update(index_elements=["instrument"], set_={"history_exhausted_before": before, "updated_at": utc_now()}))


def table_row_counts(engine: Engine) -> dict[str, int]:
    with engine.connect() as connection:
        return {table.name: connection.execute(select(func.count()).select_from(table)).scalar() for table in metadata.sorted_tables}


def main() -> None:
    from fxdesk.functions.config import Settings

    db_path = Settings().market_db_path
    engine = make_engine(db_path)
    print(f"Market store: {db_path}\n")
    inspector = inspect(engine)
    for table_name, row_count in table_row_counts(engine).items():
        column_names = [column["name"] for column in inspector.get_columns(table_name)]
        print(f"{table_name:<16} {row_count:>7} rows   {', '.join(column_names)}")


if __name__ == "__main__":
    main()
