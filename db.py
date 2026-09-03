"""
Database Layer for Salesforce to PostgreSQL Pipeline
Provides schema definitions, table initialization, and idempotent upserts.
Uses SQLAlchemy Core for compatibility with PostgreSQL and seamless fallback to SQLite for local development.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from sqlalchemy import (
    Column,
    DateTime,
    Float,
    MetaData,
    Numeric,
    String,
    Table,
    Text,
    create_engine,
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
    Column("raw_data", Text),  # JSON string representation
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

class DatabaseManager:
    def __init__(self, db_url: str):
        self.db_url = db_url
        self.is_sqlite = False
        self.engine = self._init_engine(db_url)

    def _init_engine(self, db_url: str):
        try:
            engine = create_engine(db_url, pool_pre_ping=True)
            # Test connection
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
        logger.info("Database schema initialized.")

    def upsert_records(self, table: Table, records: List[Dict[str, Any]]) -> int:
        """
        Performs an idempotent upsert into the target table.
        Uses ON CONFLICT (id) DO UPDATE.
        """
        if not records:
            return 0

        dialect_name = self.engine.dialect.name

        with self.engine.begin() as conn:
            if dialect_name == "postgresql":
                for rec in records:
                    stmt = pg_insert(table).values(**rec)
                    update_dict = {
                        col.name: stmt.excluded[col.name]
                        for col in table.columns
                        if col.name != "id"
                    }
                    stmt = stmt.on_conflict_do_update(
                        index_elements=["id"],
                        set_=update_dict
                    )
                    conn.execute(stmt)
            else:
                # SQLite dialect
                for rec in records:
                    stmt = sqlite_insert(table).values(**rec)
                    update_dict = {
                        col.name: stmt.excluded[col.name]
                        for col in table.columns
                        if col.name != "id"
                    }
                    stmt = stmt.on_conflict_do_update(
                        index_elements=["id"],
                        set_=update_dict
                    )
                    conn.execute(stmt)

        return len(records)

    def get_record_count(self, table_name: str) -> int:
        with self.engine.connect() as conn:
            result = conn.execute(text(f"SELECT count(*) FROM {table_name}"))
            return result.scalar() or 0
