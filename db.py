"""
Database Layer for Salesforce to PostgreSQL Pipeline
Provides schema definitions, table initialization, change history tracking (audit trail),
and idempotent upserts for both PostgreSQL and SQLite.
"""

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy import (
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
    select,
    text,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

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
    Column("record_id", String(18), nullable=False),   # Salesforce 18-char ID
    Column("field_name", String(100), nullable=False), # e.g., 'annual_revenue', 'stage_name'
    Column("old_value", Text),
    Column("new_value", Text),
    Column("changed_at", DateTime(timezone=True)),      # Salesforce LastModifiedDate
    Column("synced_at", DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)),
)

# Define Pipeline Sync Run Execution History Table
sf_sync_history = Table(
    "sf_sync_history",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("status", String(20), nullable=False),       # 'SUCCESS', 'FAILED'
    Column("started_at", DateTime(timezone=True)),
    Column("completed_at", DateTime(timezone=True)),
    Column("duration_seconds", Float),
    Column("accounts_synced", Integer, default=0),
    Column("contacts_synced", Integer, default=0),
    Column("opportunities_synced", Integer, default=0),
    Column("history_changes_logged", Integer, default=0),
    Column("error_message", Text),
)

# Fields to ignore when diffing for history (metadata & raw payloads)
IGNORED_DIFF_FIELDS = {"raw_data", "synced_at", "created_date", "last_modified_date"}

class DatabaseManager:
    def __init__(self, db_url: str):
        self.db_url = db_url
        self.is_sqlite = False
        self.engine = self._init_engine(db_url)

    def _init_engine(self, db_url: str):
        try:
            extra_args = {}
            if "postgresql" in db_url:
                extra_args["connect_args"] = {"connect_timeout": 3}
            engine = create_engine(db_url, pool_pre_ping=True, **extra_args)
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            logger.info(f"Connected to database successfully ({db_url.split('@')[-1] if '@' in db_url else db_url})")
            return engine
        except Exception as e:
            if "postgresql" in db_url:
                logger.warning(f"PostgreSQL connection failed: {e}")
                fallback_url = "sqlite:///local_salesforce_crm.db"
                logger.warning(f"Falling back to local SQLite database: {fallback_url}")
                logger.info("To use PostgreSQL, start your local PostgreSQL service and run setup_postgres.sh")
                self.is_sqlite = True
                self.db_url = fallback_url
                fallback_engine = create_engine(fallback_url)
                return fallback_engine
            raise

    def init_schema(self):
        """Creates tables if they do not exist."""
        metadata.create_all(self.engine)
        logger.info("Database schema initialized (including history tables).")

    def upsert_records_with_history(
        self, table: Table, object_type: str, records: List[Dict[str, Any]]
    ) -> Tuple[int, int]:
        """
        Performs an idempotent upsert while automatically detecting field changes
        and logging field-level diffs to `sf_field_history`.
        """
        if not records:
            return 0, 0

        now_utc = datetime.now(timezone.utc)
        record_ids = [r["id"] for r in records if "id" in r]
        history_entries = []

        with self.engine.begin() as conn:
            # 1. Fetch existing records to detect diffs
            stmt = select(table).where(table.c.id.in_(record_ids))
            existing_rows = conn.execute(stmt).fetchall()
            existing_map = {row._mapping["id"]: row._mapping for row in existing_rows}

            for rec in records:
                rec_id = rec.get("id")
                if not rec_id:
                    continue

                if rec_id in existing_map:
                    old_row = existing_map[rec_id]
                    # Check each field for changes
                    for col_name, new_val in rec.items():
                        if col_name in IGNORED_DIFF_FIELDS or col_name == "id":
                            continue

                        old_val = old_row.get(col_name)

                        # Normalize string representations for comparison
                        old_str = "" if old_val is None else str(old_val)
                        new_str = "" if new_val is None else str(new_val)

                        if old_str != new_str:
                            history_entries.append({
                                "object_type": object_type,
                                "record_id": rec_id,
                                "field_name": col_name,
                                "old_value": old_str if old_val is not None else None,
                                "new_value": new_str if new_val is not None else None,
                                "changed_at": rec.get("last_modified_date") or now_utc,
                                "synced_at": now_utc,
                            })
                else:
                    # New record inserted
                    history_entries.append({
                        "object_type": object_type,
                        "record_id": rec_id,
                        "field_name": "__created__",
                        "old_value": None,
                        "new_value": "RECORD_CREATED",
                        "changed_at": rec.get("created_date") or now_utc,
                        "synced_at": now_utc,
                    })

            # 2. Log history diffs
            if history_entries:
                conn.execute(sf_field_history.insert(), history_entries)

            # 3. Perform Upsert
            dialect_name = self.engine.dialect.name
            if dialect_name == "postgresql":
                for rec in records:
                    upsert_stmt = pg_insert(table).values(**rec)
                    update_dict = {
                        col.name: upsert_stmt.excluded[col.name]
                        for col in table.columns
                        if col.name != "id"
                    }
                    upsert_stmt = upsert_stmt.on_conflict_do_update(
                        index_elements=["id"],
                        set_=update_dict
                    )
                    conn.execute(upsert_stmt)
            else:
                for rec in records:
                    upsert_stmt = sqlite_insert(table).values(**rec)
                    update_dict = {
                        col.name: upsert_stmt.excluded[col.name]
                        for col in table.columns
                        if col.name != "id"
                    }
                    upsert_stmt = upsert_stmt.on_conflict_do_update(
                        index_elements=["id"],
                        set_=update_dict
                    )
                    conn.execute(upsert_stmt)

        return len(records), len(history_entries)

    def log_sync_run(
        self,
        status: str,
        started_at: datetime,
        completed_at: datetime,
        accounts_synced: int = 0,
        contacts_synced: int = 0,
        opportunities_synced: int = 0,
        history_changes_logged: int = 0,
        error_message: Optional[str] = None
    ) -> int:
        """Records the pipeline run details into sf_sync_history."""
        duration = (completed_at - started_at).total_seconds()
        entry = {
            "status": status,
            "started_at": started_at,
            "completed_at": completed_at,
            "duration_seconds": duration,
            "accounts_synced": accounts_synced,
            "contacts_synced": contacts_synced,
            "opportunities_synced": opportunities_synced,
            "history_changes_logged": history_changes_logged,
            "error_message": error_message
        }
        with self.engine.begin() as conn:
            result = conn.execute(sf_sync_history.insert().values(**entry))
            return result.inserted_primary_key[0] if result.inserted_primary_key else 0

    def get_record_count(self, table_name: str) -> int:
        with self.engine.connect() as conn:
            result = conn.execute(text(f"SELECT count(*) FROM {table_name}"))
            return result.scalar() or 0
