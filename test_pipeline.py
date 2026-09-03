"""
Automated Test Suite for Salesforce to PostgreSQL Pipeline
Validates:
1. Dummy data generation (Accounts, Contacts, Opportunities)
2. Mock Salesforce REST API server & OAuth2 authentication
3. SOQL query parsing and pagination
4. Data extraction, transformation, and database loading
5. Pipeline idempotency (running twice does not create duplicate records)
"""

import os
import subprocess
import time
import unittest
from datetime import datetime
from dotenv import load_dotenv

import requests
from db import DatabaseManager, sf_accounts, sf_contacts, sf_opportunities
from salesforce_client import SalesforceClient
from pipeline import SalesforceETLPipeline
from seed_data import seed_mock_file

load_dotenv()

class TestSalesforcePipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # 1. Seed dummy data
        cls.data = seed_mock_file()

        # 2. Start mock server in a subprocess
        cls.server_proc = subprocess.Popen(
            [os.sys.executable, "mock_salesforce_api.py"],
            cwd=os.path.dirname(__file__),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE
        )
        time.sleep(1.5)  # Wait for server startup

        # Verify server is responsive
        try:
            r = requests.get("http://127.0.0.1:8001/health", timeout=3)
            assert r.status_code == 200
        except Exception as e:
            cls.server_proc.kill()
            raise RuntimeError(f"Failed to connect to mock Salesforce API: {e}")

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "server_proc") and cls.server_proc:
            cls.server_proc.terminate()
            cls.server_proc.wait()

    def test_01_oauth_authentication(self):
        client = SalesforceClient(
            instance_url="http://127.0.0.1:8001",
            use_mock=True
        )
        client.authenticate()
        self.assertIsNotNone(client.access_token)
        self.assertTrue(client.access_token.startswith("00D"))

    def test_02_soql_account_query(self):
        client = SalesforceClient(
            instance_url="http://127.0.0.1:8001",
            use_mock=True
        )
        records = client.query_all("SELECT Id, Name, Industry, AnnualRevenue FROM Account")
        self.assertGreater(len(records), 0)
        self.assertIn("Name", records[0])
        self.assertIn("Id", records[0])

    def test_03_pipeline_execution_and_idempotency(self):
        pipeline = SalesforceETLPipeline()

        # Run pipeline first time
        pipeline.run()

        db_manager = pipeline.db_manager
        acc_count_run1 = db_manager.get_record_count("sf_accounts")
        con_count_run1 = db_manager.get_record_count("sf_contacts")
        opp_count_run1 = db_manager.get_record_count("sf_opportunities")

        self.assertGreater(acc_count_run1, 0, "Expected at least 1 account in DB")
        self.assertGreater(con_count_run1, 0, "Expected at least 1 contact in DB")
        self.assertGreater(opp_count_run1, 0, "Expected at least 1 opportunity in DB")

        # Run pipeline second time (Idempotency check)
        pipeline.run()

        acc_count_run2 = db_manager.get_record_count("sf_accounts")
        con_count_run2 = db_manager.get_record_count("sf_contacts")
        opp_count_run2 = db_manager.get_record_count("sf_opportunities")

        self.assertEqual(acc_count_run1, acc_count_run2, "Record count must remain identical after second sync")
        self.assertEqual(con_count_run1, con_count_run2, "Record count must remain identical after second sync")
        self.assertEqual(opp_count_run1, opp_count_run2, "Record count must remain identical after second sync")

if __name__ == "__main__":
    unittest.main()
