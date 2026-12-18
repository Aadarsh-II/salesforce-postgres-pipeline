"""
Salesforce to PostgreSQL ETL Pipeline (v2.0)
Orchestrates:
1. Extraction: Queries Salesforce CRM REST API for business data records (Accounts, Contacts, Opportunities).
   Explicitly skips document and attachment objects (ContentVersion, Attachment, etc.).
2. Transformation: Cleans fields, converts timestamps, and serializes raw JSON.
3. Loading & History Tracking: Idempotently upserts records into PostgreSQL while automatically
   detecting field-level diffs and logging them to `sf_field_history`.
4. Run Logging & Notifications: Records run details to `sf_sync_history` and emits webhook alerts.
"""

import json
import logging
import os
import sys
from contextlib import closing
from datetime import datetime, timezone
from itertools import islice
from typing import Optional

from dotenv import load_dotenv

from db import (
    DatabaseManager,
    sf_accounts,
    sf_contacts,
    sf_opportunities,
)
from settings import SalesforceConfig, database_url
from webhook import WebhookNotifier

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("ETLPipeline")

load_dotenv()


def parse_sf_timestamp(val):
    if not val:
        return None
    try:
        clean_val = val.replace("+0000", "+00:00")
        return datetime.fromisoformat(clean_val)
    except ValueError as exc:
        raise ValueError("Invalid Salesforce timestamp") from exc


def transform_account(rec: dict) -> dict:
    return {
        "id": rec.get("Id"),
        "name": rec.get("Name") or "Unnamed Account",
        "type": rec.get("Type"),
        "industry": rec.get("Industry"),
        "annual_revenue": rec.get("AnnualRevenue"),
        "phone": rec.get("Phone"),
        "website": rec.get("Website"),
        "billing_city": rec.get("BillingCity"),
        "billing_state": rec.get("BillingState"),
        "billing_country": rec.get("BillingCountry"),
        "created_date": parse_sf_timestamp(rec.get("CreatedDate")),
        "last_modified_date": parse_sf_timestamp(rec.get("LastModifiedDate")),
        "raw_data": json.dumps(rec),
    }


def transform_contact(rec: dict) -> dict:
    return {
        "id": rec.get("Id"),
        "account_id": rec.get("AccountId"),
        "first_name": rec.get("FirstName"),
        "last_name": rec.get("LastName") or "",
        "title": rec.get("Title"),
        "email": rec.get("Email"),
        "phone": rec.get("Phone"),
        "created_date": parse_sf_timestamp(rec.get("CreatedDate")),
        "last_modified_date": parse_sf_timestamp(rec.get("LastModifiedDate")),
        "raw_data": json.dumps(rec),
    }


def transform_opportunity(rec: dict) -> dict:
    return {
        "id": rec.get("Id"),
        "account_id": rec.get("AccountId"),
        "name": rec.get("Name"),
        "stage_name": rec.get("StageName"),
        "amount": rec.get("Amount"),
        "probability": rec.get("Probability"),
        "close_date": rec.get("CloseDate"),
        "created_date": parse_sf_timestamp(rec.get("CreatedDate")),
        "last_modified_date": parse_sf_timestamp(rec.get("LastModifiedDate")),
        "raw_data": json.dumps(rec),
    }


OBJECTS = {
    "accounts": (
        "Account",
        sf_accounts,
        transform_account,
        "Id, Name, Type, Industry, AnnualRevenue, Phone, Website, BillingCity, BillingState, BillingCountry",
    ),
    "contacts": (
        "Contact",
        sf_contacts,
        transform_contact,
        "Id, AccountId, FirstName, LastName, Title, Email, Phone",
    ),
    "opportunities": (
        "Opportunity",
        sf_opportunities,
        transform_opportunity,
        "Id, AccountId, Name, StageName, Amount, Probability, CloseDate",
    ),
}


class SalesforceETLPipeline:
    def __init__(self, use_bulk_api: Optional[bool] = None, *, config=None, manager=None):
        config = config or SalesforceConfig.from_env()
        self.use_bulk_api = config.use_bulk_api if use_bulk_api is None else use_bulk_api
        self.sf_client = config.client()
        self.db_manager = manager or DatabaseManager(database_url())
        self.notifier = WebhookNotifier()
        self.batch_size = int(os.getenv("BATCH_SIZE", "200"))
        if not 1 <= self.batch_size <= 1000:
            raise ValueError("BATCH_SIZE must be between 1 and 1000")

    def _sync(self, key, metrics, progress, run_id):
        name, table, transform, fields = OBJECTS[key]
        soql = f"SELECT {fields}, CreatedDate, LastModifiedDate FROM {name}"
        if self.use_bulk_api:
            source = self.sf_client.iter_bulk_query(soql, page_size=self.batch_size)
        else:
            source = self.sf_client.query(soql)

        with closing(source):
            while batch := list(islice(source, self.batch_size)):
                accepted, changes = self.db_manager.upsert_records_with_history(
                    table, name, [transform(r) for r in batch], run_id=run_id, counter=f"{key}_synced"
                )
                # A batch contributes to the run only after both writes commit.
                metrics[f"{key}_synced"] += accepted
                metrics["history_changes_logged"] += changes
                progress("3. EXTRACTION & LOAD", f"{name}: {accepted} synced, {changes} changes")

    def run(self, *, objects=None, progress=None):
        selected = tuple(OBJECTS if objects is None else objects)
        if not selected or not set(selected) <= OBJECTS.keys():
            raise ValueError("Select at least one supported object")
        started = datetime.now(timezone.utc)
        metrics = {f"{k}_synced": 0 for k in OBJECTS}
        metrics["history_changes_logged"] = 0

        def report(step, message):
            logger.info(message)
            if progress:
                progress(step, message, dict(metrics))

        run_id = None

        def record(status, error=None):
            completed = datetime.now(timezone.utc)
            self.db_manager.log_sync_run(
                status, started, completed, error_message=error, run_id=run_id, **metrics
            )

        def notify(status, error=None):
            result = dict(
                metrics,
                status=status,
                duration_seconds=(datetime.now(timezone.utc) - started).total_seconds(),
            )
            try:
                self.notifier.send_notification(status, result, error_message=error)
            except Exception:
                logger.warning("Could not deliver %s notification", status)
            return result

        try:
            report("1. SCHEMA INIT", "Checking database schema")
            self.db_manager.init_schema()
            run_id = self.db_manager.log_sync_run("RUNNING", started, None)
            report("2. AUTHENTICATION", "Authenticating Salesforce client")
            self.sf_client.authenticate()
            for key in selected:
                report(
                    "3. EXTRACTION & LOAD",
                    f"Loading {key} via {'Bulk' if self.use_bulk_api else 'REST'}",
                )
                self._sync(key, metrics, report, run_id)
            report("4. AUDIT & LOGGING", "Recording committed totals")
            record("SUCCESS")
        except Exception as exc:
            # Database exceptions can include credentials and raw CRM values.
            reason = f"{type(exc).__name__} during sync"
            try:
                record("FAILED", reason)
            except Exception:
                logger.error("Could not persist failed run")
            notify("FAILED", reason)
            raise
        finally:
            self.sf_client.session.close()
        return notify("SUCCESS")


if __name__ == "__main__":
    SalesforceETLPipeline().run()
