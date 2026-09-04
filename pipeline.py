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
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from dotenv import load_dotenv

from db import (
    DatabaseManager,
    sf_accounts,
    sf_contacts,
    sf_opportunities,
    sf_field_history,
    sf_sync_history,
)
from salesforce_client import SalesforceClient
from webhook import WebhookNotifier

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("ETLPipeline")

load_dotenv()

def parse_sf_timestamp(val):
    if not val:
        return None
    try:
        clean_val = val.replace("+0000", "+00:00")
        return datetime.fromisoformat(clean_val)
    except Exception:
        return None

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
        "raw_data": json.dumps(rec)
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
        "raw_data": json.dumps(rec)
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
        "raw_data": json.dumps(rec)
    }

class SalesforceETLPipeline:
    def __init__(self, use_bulk_api: Optional[bool] = None):
        use_mock = os.getenv("USE_MOCK_SALESFORCE", "true").lower() in ("true", "1", "yes")
        instance_url = os.getenv("SALESFORCE_INSTANCE_URL", "http://127.0.0.1:8001")
        db_url = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/salesforce_crm")

        if use_bulk_api is None:
            self.use_bulk_api = os.getenv("USE_BULK_API", "false").lower() in ("true", "1", "yes")
        else:
            self.use_bulk_api = use_bulk_api

        self.sf_client = SalesforceClient(
            instance_url=instance_url,
            login_url=os.getenv("SALESFORCE_LOGIN_URL", "https://login.salesforce.com"),
            client_id=os.getenv("SALESFORCE_CLIENT_ID"),
            client_secret=os.getenv("SALESFORCE_CLIENT_SECRET"),
            username=os.getenv("SALESFORCE_USERNAME"),
            password=os.getenv("SALESFORCE_PASSWORD"),
            security_token=os.getenv("SALESFORCE_SECURITY_TOKEN"),
            auth_method=os.getenv("AUTH_METHOD", "password"),
            jwt_key_file=os.getenv("SALESFORCE_JWT_KEY_FILE"),
            jwt_key_pem=os.getenv("SALESFORCE_JWT_KEY_PEM"),
            api_version=os.getenv("SALESFORCE_API_VERSION", "v59.0"),
            use_mock=use_mock
        )

        self.db_manager = DatabaseManager(db_url)
        self.notifier = WebhookNotifier()

    def _fetch_records(self, soql: str, object_name: str) -> list:
        if self.use_bulk_api:
            logger.info(f"Extracting {object_name} records using Salesforce Bulk API 2.0...")
            records = self.sf_client.bulk_query_all(soql)
        else:
            logger.info(f"Extracting {object_name} records using Salesforce REST Query API...")
            records = self.sf_client.query_all(soql)
        logger.info(f"Extracted {len(records)} {object_name} records.")
        return records

    def sync_accounts(self) -> tuple:
        soql = (
            "SELECT Id, Name, Type, Industry, AnnualRevenue, Phone, Website, "
            "BillingCity, BillingState, BillingCountry, CreatedDate, LastModifiedDate "
            "FROM Account"
        )
        raw_records = self._fetch_records(soql, "Account")
        transformed = [transform_account(r) for r in raw_records]
        upserted, diffs = self.db_manager.upsert_records_with_history(sf_accounts, "Account", transformed)
        logger.info(f"Upserted {upserted} Accounts (logged {diffs} field changes).")
        return upserted, diffs

    def sync_contacts(self) -> tuple:
        soql = (
            "SELECT Id, AccountId, FirstName, LastName, Title, Email, Phone, "
            "CreatedDate, LastModifiedDate "
            "FROM Contact"
        )
        raw_records = self._fetch_records(soql, "Contact")
        transformed = [transform_contact(r) for r in raw_records]
        upserted, diffs = self.db_manager.upsert_records_with_history(sf_contacts, "Contact", transformed)
        logger.info(f"Upserted {upserted} Contacts (logged {diffs} field changes).")
        return upserted, diffs

    def sync_opportunities(self) -> tuple:
        soql = (
            "SELECT Id, AccountId, Name, StageName, Amount, Probability, CloseDate, "
            "CreatedDate, LastModifiedDate "
            "FROM Opportunity"
        )
        raw_records = self._fetch_records(soql, "Opportunity")
        transformed = [transform_opportunity(r) for r in raw_records]
        upserted, diffs = self.db_manager.upsert_records_with_history(sf_opportunities, "Opportunity", transformed)
        logger.info(f"Upserted {upserted} Opportunities (logged {diffs} field changes).")
        return upserted, diffs

    def run(self):
        started_at = datetime.now(timezone.utc)
        start_time = time.time()
        logger.info("==========================================")
        logger.info("Starting Salesforce -> Database ETL Sync (v2.0)")
        logger.info(f"Extraction Mode: {'Bulk API 2.0 (High Volume)' if self.use_bulk_api else 'Standard REST Query API'}")
        logger.info("==========================================")

        acc_count = con_count = opp_count = total_diffs = 0

        try:
            # 1. Initialize schema
            self.db_manager.init_schema()

            # 2. Authenticate
            self.sf_client.authenticate()

            # 3. Synchronize core CRM data
            acc_count, acc_diffs = self.sync_accounts()
            con_count, con_diffs = self.sync_contacts()
            opp_count, opp_diffs = self.sync_opportunities()

            total_diffs = acc_diffs + con_diffs + opp_diffs
            completed_at = datetime.now(timezone.utc)
            duration = time.time() - start_time

            # 4. Record execution to sf_sync_history
            self.db_manager.log_sync_run(
                status="SUCCESS",
                started_at=started_at,
                completed_at=completed_at,
                accounts_synced=acc_count,
                contacts_synced=con_count,
                opportunities_synced=opp_count,
                history_changes_logged=total_diffs
            )

            # 5. Send Webhook Notification
            metrics = {
                "status": "SUCCESS",
                "duration_seconds": duration,
                "accounts_synced": acc_count,
                "contacts_synced": con_count,
                "opportunities_synced": opp_count,
                "history_changes_logged": total_diffs
            }
            self.notifier.send_notification("SUCCESS", metrics)

            logger.info("==========================================")
            logger.info("ETL Sync Completed Successfully!")
            logger.info(f" - Accounts Synced:      {acc_count}")
            logger.info(f" - Contacts Synced:      {con_count}")
            logger.info(f" - Opportunities Synced: {opp_count}")
            logger.info(f" - History Diffs Logged: {total_diffs}")
            logger.info(f" - Total Time:           {duration:.2f}s")
            logger.info("==========================================")
            return metrics

        except Exception as e:
            completed_at = datetime.now(timezone.utc)
            duration = time.time() - start_time
            logger.error(f"ETL Sync Failed: {e}", exc_info=True)

            self.db_manager.log_sync_run(
                status="FAILED",
                started_at=started_at,
                completed_at=completed_at,
                accounts_synced=acc_count,
                contacts_synced=con_count,
                opportunities_synced=opp_count,
                history_changes_logged=total_diffs,
                error_message=str(e)
            )

            metrics = {
                "status": "FAILED",
                "duration_seconds": duration,
                "accounts_synced": acc_count,
                "contacts_synced": con_count,
                "opportunities_synced": opp_count,
                "history_changes_logged": total_diffs
            }
            self.notifier.send_notification("FAILED", metrics, error_message=str(e))
            raise

if __name__ == "__main__":
    pipeline = SalesforceETLPipeline()
    pipeline.run()
