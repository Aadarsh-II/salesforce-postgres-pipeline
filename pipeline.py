"""
Salesforce to PostgreSQL ETL Pipeline
Orchestrates:
1. Extraction: Queries Salesforce CRM REST API for business data records (Accounts, Contacts, Opportunities).
   Explicitly skips document and attachment objects (ContentVersion, Attachment, etc.).
2. Transformation: Cleans fields, converts timestamps, and serializes raw JSON.
3. Loading: Idempotently upserts records into PostgreSQL.
"""

import json
import logging
import os
import sys
import time
from datetime import datetime
from dotenv import load_dotenv

from db import DatabaseManager, sf_accounts, sf_contacts, sf_opportunities
from salesforce_client import SalesforceClient

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("ETLPipeline")

# Load environment configuration
load_dotenv()

def parse_sf_timestamp(val):
    if not val:
        return None
    try:
        # Salesforce timestamps: "2026-01-15T10:30:00.000+0000" or ISO format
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
    def __init__(self):
        use_mock = os.getenv("USE_MOCK_SALESFORCE", "true").lower() in ("true", "1", "yes")
        instance_url = os.getenv("SALESFORCE_INSTANCE_URL", "http://127.0.0.1:8001")
        db_url = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/salesforce_crm")

        self.sf_client = SalesforceClient(
            instance_url=instance_url,
            login_url=os.getenv("SALESFORCE_LOGIN_URL", "https://login.salesforce.com"),
            client_id=os.getenv("SALESFORCE_CLIENT_ID"),
            client_secret=os.getenv("SALESFORCE_CLIENT_SECRET"),
            username=os.getenv("SALESFORCE_USERNAME"),
            password=os.getenv("SALESFORCE_PASSWORD"),
            security_token=os.getenv("SALESFORCE_SECURITY_TOKEN"),
            api_version=os.getenv("SALESFORCE_API_VERSION", "v59.0"),
            use_mock=use_mock
        )

        self.db_manager = DatabaseManager(db_url)

    def sync_accounts(self) -> int:
        logger.info("Extracting Accounts from Salesforce REST API...")
        soql = (
            "SELECT Id, Name, Type, Industry, AnnualRevenue, Phone, Website, "
            "BillingCity, BillingState, BillingCountry, CreatedDate, LastModifiedDate "
            "FROM Account"
        )
        raw_records = self.sf_client.query_all(soql)
        logger.info(f"Extracted {len(raw_records)} Account records.")

        transformed = [transform_account(r) for r in raw_records]
        count = self.db_manager.upsert_records(sf_accounts, transformed)
        logger.info(f"Upserted {count} Accounts into database.")
        return count

    def sync_contacts(self) -> int:
        logger.info("Extracting Contacts from Salesforce REST API...")
        soql = (
            "SELECT Id, AccountId, FirstName, LastName, Title, Email, Phone, "
            "CreatedDate, LastModifiedDate "
            "FROM Contact"
        )
        raw_records = self.sf_client.query_all(soql)
        logger.info(f"Extracted {len(raw_records)} Contact records.")

        transformed = [transform_contact(r) for r in raw_records]
        count = self.db_manager.upsert_records(sf_contacts, transformed)
        logger.info(f"Upserted {count} Contacts into database.")
        return count

    def sync_opportunities(self) -> int:
        logger.info("Extracting Opportunities from Salesforce REST API...")
        soql = (
            "SELECT Id, AccountId, Name, StageName, Amount, Probability, CloseDate, "
            "CreatedDate, LastModifiedDate "
            "FROM Opportunity"
        )
        raw_records = self.sf_client.query_all(soql)
        logger.info(f"Extracted {len(raw_records)} Opportunity records.")

        transformed = [transform_opportunity(r) for r in raw_records]
        count = self.db_manager.upsert_records(sf_opportunities, transformed)
        logger.info(f"Upserted {count} Opportunities into database.")
        return count

    def run(self):
        start_time = time.time()
        logger.info("==========================================")
        logger.info("Starting Salesforce -> Database ETL Sync")
        logger.info("==========================================")

        # 1. Initialize schema
        self.db_manager.init_schema()

        # 2. Authenticate
        self.sf_client.authenticate()

        # 3. Synchronize core CRM data
        # Note: Document/Attachment objects are intentionally excluded
        acc_count = self.sync_accounts()
        con_count = self.sync_contacts()
        opp_count = self.sync_opportunities()

        elapsed = time.time() - start_time
        logger.info("==========================================")
        logger.info("ETL Sync Completed Successfully!")
        logger.info(f" - Accounts Synced:      {acc_count}")
        logger.info(f" - Contacts Synced:      {con_count}")
        logger.info(f" - Opportunities Synced: {opp_count}")
        logger.info(f" - Total Time:           {elapsed:.2f}s")
        logger.info("==========================================")

if __name__ == "__main__":
    pipeline = SalesforceETLPipeline()
    pipeline.run()
