"""
Database Layer for Salesforce to PostgreSQL Pipeline
Provides schema definitions, table initialization, change history tracking (audit trail),
and idempotent upserts for both PostgreSQL and SQLite.
"""

import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    Text,
    create_engine,
    event,
    func,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import make_url

logger = logging.getLogger(__name__)

metadata = MetaData()

# Define Accounts Table
sf_accounts = Table(
    "sf_accounts",
    metadata,
    Column("id", String(18), primary_key=True),
    Column("name", String(255), nullable=False),
    Column("type", String(100)),
    Column("industry", String(100)),
    Column("annual_revenue", Numeric(18, 2)),
    Column("phone", String(50)),
    Column("website", String(255)),
    Column("billing_city", String(100)),
    Column("billing_state", String(50)),
    Column("billing_country", String(100)),
    Column("created_date", DateTime(timezone=True)),
    Column("last_modified_date", DateTime(timezone=True)),
    Column("raw_data", Text),
    Column("synced_at", DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)),
)

# Define Contacts Table
sf_contacts = Table(
    "sf_contacts",
    metadata,
    Column("id", String(18), primary_key=True),
    Column("account_id", String(18)),
    Column("first_name", String(100)),
    Column("last_name", String(100)),
    Column("title", String(150)),
    Column("email", String(255)),
    Column("phone", String(50)),
    Column("created_date", DateTime(timezone=True)),
    Column("last_modified_date", DateTime(timezone=True)),
    Column("raw_data", Text),
    Column("synced_at", DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)),
)

# Define Opportunities Table
sf_opportunities = Table(
    "sf_opportunities",
    metadata,
    Column("id", String(18), primary_key=True),
    Column("account_id", String(18)),
    Column("name", String(255)),
    Column("stage_name", String(100)),
    Column("amount", Numeric(18, 2)),
    Column("probability", Float),
    Column("close_date", String(50)),
    Column("created_date", DateTime(timezone=True)),
    Column("last_modified_date", DateTime(timezone=True)),
    Column("raw_data", Text),
    Column("synced_at", DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)),
)

# Define Field History / Change Audit Trail Table
sf_field_history = Table(
    "sf_field_history",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("object_type", String(50), nullable=False),  # e.g., 'Account', 'Contact', 'Opportunity'
    Column("record_id", String(18), nullable=False),  # Salesforce 18-char ID
    Column("field_name", String(100), nullable=False),  # e.g., 'annual_revenue', 'stage_name'
    Column("old_value", Text),
    Column("new_value", Text),
    Column("changed_at", DateTime(timezone=True)),  # Salesforce LastModifiedDate
    Column("synced_at", DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)),
)

# Define Pipeline Sync Run Execution History Table
sf_sync_history = Table(
    "sf_sync_history",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("status", String(20), nullable=False),  # 'SUCCESS', 'FAILED'
    Column("started_at", DateTime(timezone=True)),
    Column("completed_at", DateTime(timezone=True)),
    Column("duration_seconds", Float),
    Column("accounts_synced", Integer, default=0),
    Column("contacts_synced", Integer, default=0),
    Column("opportunities_synced", Integer, default=0),
    Column("history_changes_logged", Integer, default=0),
    Column("error_message", Text),
)


sf_deletion_events = Table(
    "sf_deletion_events",
    metadata,
    Column("object_type", String(50), primary_key=True),
    Column("record_id", String(18), primary_key=True),
    Column("deleted_at", DateTime(timezone=True), primary_key=True),
    Column("run_id", Integer, nullable=False),
)

# Operational state is not part of the SQL workbench's CRM allowlist.
operations = MetaData()
writer = Table(
    "sf_sync_writer",
    operations,
    Column("id", Integer, primary_key=True),
    Column("source", String(255)),
    Column("run_id", Integer),
    Column("heartbeat", DateTime(timezone=True)),
)
checkpoints = Table(
    "sf_sync_checkpoints",
    operations,
    Column("source", String(255), primary_key=True),
    Column("object_type", String(50), primary_key=True),
    Column("covered_until", DateTime(timezone=True), nullable=False),
    Column("deletion_gap", Boolean, nullable=False),
)
sync_costs = Table(
    "sf_sync_costs",
    operations,
    Column("run_id", Integer, primary_key=True),
    Column("sync_mode", String(100), nullable=False),
    Column("api_requests", Integer, nullable=False),
    Column("downloaded", Integer, nullable=False),
    Column("changed", Integer, nullable=False),
    Column("skipped", Integer, nullable=False),
    Column("deletions", Integer, nullable=False),
    Column("deletion_gap", Boolean, nullable=False),
)


class SyncBusy(Exception):
    """Another process owns this destination."""


class SourceMismatch(Exception):
    """A CRM database belongs to one Salesforce org and integration user."""


@event.listens_for(metadata, "after_create")
def grant_studio_reads(metadata, conn, tables, **kwargs):
    if conn.dialect.name == "postgresql" and tables:
        reader = conn.exec_driver_sql(
            "SELECT 1 FROM pg_roles WHERE rolname = 'sf_studio_reader' "
            "AND pg_has_role(current_user, oid, 'MEMBER')"
        ).scalar()
        if reader:
            # Only grant on tables defined here, never on unrelated public data.
            for table in tables:
                conn.exec_driver_sql(f"GRANT SELECT ON {table.name} TO sf_studio_reader")


# Fields to ignore when diffing for history (metadata & raw payloads)
IGNORED_DIFF_FIELDS = {"raw_data", "synced_at", "created_date", "last_modified_date"}


def utc(value):
    if value is None:
        return None
    return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


def normalize(column, value):
    if value is None or value == "":
        return None
    if isinstance(column.type, Float):
        return float(value)
    if isinstance(column.type, Numeric):
        return Decimal(str(value)).quantize(Decimal(1).scaleb(-column.type.scale))
    return value


class DatabaseManager:
    def __init__(self, db_url):
        url = make_url(db_url)
        if url.drivername == "postgresql":
            url = url.set(drivername="postgresql+psycopg2")
        if url.drivername not in ("postgresql+psycopg2", "sqlite", "sqlite+pysqlite"):
            raise ValueError("Expected a PostgreSQL or SQLite URL")
        self.is_sqlite = url.get_backend_name() == "sqlite"
        self.db_url = url
        args = {"timeout": 15} if self.is_sqlite else {"connect_timeout": 5}
        self.engine = create_engine(url, pool_pre_ping=True, connect_args=args, hide_parameters=True)
        try:
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception:
            self.engine.dispose()
            raise

    def init_schema(self):
        """Creates tables if they do not exist."""
        with self.engine.begin() as conn:
            if self.is_sqlite:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            else:
                conn.exec_driver_sql("SELECT pg_advisory_xact_lock(hashtext('sf_schema_init'))")
            metadata.create_all(conn)
            operations.create_all(conn)
            conn.execute(self.insert(writer).values(id=1).on_conflict_do_nothing())
        logger.info("Database schema initialized (including history tables).")

    def insert(self, table):
        return (sqlite_insert if self.is_sqlite else pg_insert)(table)

    def _claim(self, conn, run_id, now):
        # Inserting the history row already holds the SQLite write lock.
        owner = conn.execute(select(writer).with_for_update()).one()
        if owner.run_id is not None:
            if utc(owner.heartbeat) > now - timedelta(minutes=15):
                raise SyncBusy("Another sync is running")
            conn.execute(
                sf_sync_history.update()
                .where(sf_sync_history.c.id == owner.run_id)
                .values(status="FAILED", completed_at=now, error_message="Writer lease expired")
            )
        conn.execute(writer.update().values(run_id=run_id, heartbeat=now))

    def _renew(self, conn, run_id):
        # Fence every commit, including retries following a crashed worker.
        stmt = writer.update().where(writer.c.run_id == run_id)
        if conn.execute(stmt.values(heartbeat=datetime.now(timezone.utc))).rowcount != 1:
            raise SyncBusy("Writer lease lost")

    def bind_source(self, run_id, source):
        with self.engine.begin() as conn:
            self._renew(conn, run_id)
            prior = conn.scalar(select(writer.c.source))
            if prior is not None and prior != source:
                raise SourceMismatch("Use a dedicated database for this Salesforce source")
            if prior is None:
                conn.execute(writer.update().values(source=source))

    def has_records(self, table):
        with self.engine.connect() as conn:
            return conn.scalar(select(table.c.id).limit(1)) is not None

    def checkpoint(self, source, name):
        with self.engine.connect() as conn:
            return conn.execute(select(checkpoints).filter_by(source=source, object_type=name)).first()

    def finish_window(self, run_id, source, name, covered, gap, deleted):
        # All record batches have committed. Evidence and coverage now commit together.
        with self.engine.begin() as conn:
            self._renew(conn, run_id)
            logged = 0
            for start in range(0, len(deleted), 500):
                batch = [
                    dict(object_type=name, record_id=k, deleted_at=t, run_id=run_id)
                    for k, t in deleted[start : start + 500]
                ]
                result = conn.execute(
                    self.insert(sf_deletion_events).values(batch).on_conflict_do_nothing()
                )
                logged += result.rowcount
            values = dict(covered_until=covered, deletion_gap=gap)
            stmt = self.insert(checkpoints).values(source=source, object_type=name, **values)
            conn.execute(stmt.on_conflict_do_update(index_elements=["source", "object_type"], set_=values))
            return logged

    def upsert_records_with_history(
        self,
        table: Table,
        object_type: str,
        records: List[Dict[str, Any]],
        *,
        run_id=None,
        counter=None,
        costs=None,
        incremental=False,
    ) -> Tuple[int, int]:
        """
        Performs an idempotent upsert while automatically detecting field changes
        and logging field-level diffs to `sf_field_history`.
        """
        if not records:
            return 0, 0

        now = datetime.now(timezone.utc)
        batch = {}
        for row in records:
            key = row.get("id")
            if not key or len(key) > 18:
                raise ValueError(f"Invalid {object_type} ID")
            if key in batch:
                raise ValueError(f"Duplicate {object_type} ID in batch")
            batch[key] = row

        with self.engine.begin() as conn:
            # Serialize the read, diff and write together, including rows that do
            # not yet exist. Locks are released on commit or rollback.
            if self.is_sqlite:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            else:
                conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:name))"), {"name": table.name})
            if run_id is not None:
                self._renew(conn, run_id)
            existing = {
                r["id"]: r
                for r in conn.execute(select(table).where(table.c.id.in_(batch.keys()))).mappings()
            }
            history, accepted = [], []
            changed = 0
            for key, row in batch.items():
                prior = existing.get(key)
                stamp = utc(row.get("last_modified_date"))
                previous_stamp = utc(prior["last_modified_date"]) if prior else None
                if previous_stamp and (not stamp or stamp < previous_stamp):
                    continue

                values = {name: normalize(table.c[name], value) for name, value in row.items()}
                if prior is None:
                    changes = [("__created__", None, "RECORD_CREATED")]
                    changed_at = row.get("created_date")
                else:
                    changes = [
                        (name, prior[name], value)
                        for name, value in values.items()
                        if name not in IGNORED_DIFF_FIELDS and name != "id" and prior[name] != value
                    ]
                    changed_at = stamp

                if changes:
                    changed += 1
                elif (
                    incremental
                    and stamp == previous_stamp
                    and utc(row.get("created_date")) == utc(prior["created_date"])
                ):
                    continue
                for field, old, new in changes:
                    history.append(
                        dict(
                            object_type=object_type,
                            record_id=key,
                            field_name=field,
                            old_value=None if old is None else str(old),
                            new_value=None if new is None else str(new),
                            changed_at=changed_at or now,
                            synced_at=now,
                        )
                    )
                accepted.append(values)

            if history:
                for start in range(0, len(history), 500):
                    conn.execute(sf_field_history.insert().values(history[start : start + 500]))
            if accepted:
                insert = (sqlite_insert if self.is_sqlite else pg_insert)(table).values(accepted)
                stmt = insert.on_conflict_do_update(
                    index_elements=["id"],
                    set_={col.name: insert.excluded[col.name] for col in table.columns if col.name != "id"},
                )
                conn.execute(stmt)
            if run_id is not None:
                # Persist progress together with the batch. A process crash
                # cannot leave committed rows ahead of their audit counts.
                run = sf_sync_history
                conn.execute(
                    run.update()
                    .where(run.c.id == run_id)
                    .values(
                        {
                            counter: run.c[counter] + len(accepted),
                            "history_changes_logged": run.c.history_changes_logged + len(history),
                        }
                    )
                )

        if costs is not None:
            costs["changed"] += changed
            costs["skipped"] += len(records) - len(accepted)
        return len(accepted), len(history)

    def log_sync_run(
        self,
        status: str,
        started_at: datetime,
        completed_at: Optional[datetime],
        accounts_synced: int = 0,
        contacts_synced: int = 0,
        opportunities_synced: int = 0,
        history_changes_logged: int = 0,
        error_message: Optional[str] = None,
        run_id: Optional[int] = None,
        claim=False,
        costs=None,
    ) -> int:
        """Records the pipeline run details into sf_sync_history."""
        duration = (completed_at - started_at).total_seconds() if completed_at else None
        entry = {
            "status": status,
            "started_at": started_at,
            "completed_at": completed_at,
            "duration_seconds": duration,
            "accounts_synced": accounts_synced,
            "contacts_synced": contacts_synced,
            "opportunities_synced": opportunities_synced,
            "history_changes_logged": history_changes_logged,
            "error_message": error_message,
        }
        with self.engine.begin() as conn:
            if run_id is not None:
                if costs is not None:
                    self._renew(conn, run_id)
                    conn.execute(sync_costs.insert().values(run_id=run_id, **costs))
                    conn.execute(writer.update().values(run_id=None))
                conn.execute(sf_sync_history.update().where(sf_sync_history.c.id == run_id).values(**entry))
                return run_id
            result = conn.execute(sf_sync_history.insert().values(**entry))
            run_id = result.inserted_primary_key[0]
            if claim:
                self._claim(conn, run_id, started_at)
            return run_id

    def get_record_count(self, table_name: str) -> int:
        with self.engine.connect() as conn:
            result = conn.execute(select(func.count()).select_from(metadata.tables[table_name]))
            return result.scalar() or 0
