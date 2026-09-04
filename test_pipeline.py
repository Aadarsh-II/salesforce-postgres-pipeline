"""
Automated Test Suite for Salesforce to PostgreSQL Pipeline (v2.0)
Validates:
1. Dummy data generation (Accounts, Contacts, Opportunities)
2. Mock Salesforce REST API server & OAuth2 authentication
3. SOQL query parsing and pagination
4. Data extraction, transformation, and database loading
5. Pipeline idempotency (running twice does not duplicate records)
6. Change History Tracking: Modifying a field in Salesforce logs a diff to `sf_field_history`
7. Execution Logging: Pipeline runs are recorded in `sf_sync_history`
8. Webhook Notifications: Execution alerts are sent to the configured webhook
"""

import json
import os
import subprocess
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading
from dotenv import load_dotenv
import requests

from db import DatabaseManager, sf_accounts, sf_contacts, sf_opportunities, sf_field_history, sf_sync_history
from salesforce_client import SalesforceClient
from pipeline import SalesforceETLPipeline
from seed_data import seed_mock_file
from webhook import WebhookNotifier

load_dotenv()

# Webhook receiver for testing
received_webhooks = []

class WebhookTestHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length).decode("utf-8")
        received_webhooks.append(json.loads(body))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"status":"ok"}')

class TestSalesforcePipelineV2(unittest.TestCase):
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
        time.sleep(1.5)

        # Verify server is responsive
        try:
            r = requests.get("http://127.0.0.1:8001/health", timeout=3)
            assert r.status_code == 200
        except Exception as e:
            cls.server_proc.kill()
            raise RuntimeError(f"Failed to connect to mock Salesforce API: {e}")

        # 3. Start local mock webhook server on port 8002
        cls.webhook_server = HTTPServer(("127.0.0.1", 8002), WebhookTestHandler)
        cls.webhook_thread = threading.Thread(target=cls.webhook_server.serve_forever)
        cls.webhook_thread.daemon = True
        cls.webhook_thread.start()

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "server_proc") and cls.server_proc:
            cls.server_proc.terminate()
            cls.server_proc.wait()
        if hasattr(cls, "webhook_server") and cls.webhook_server:
            cls.webhook_server.shutdown()
            cls.webhook_server.server_close()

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

        # Run 1: Initial Sync
        pipeline.run()

        db_manager = pipeline.db_manager
        acc_count1 = db_manager.get_record_count("sf_accounts")
        con_count1 = db_manager.get_record_count("sf_contacts")
        opp_count1 = db_manager.get_record_count("sf_opportunities")

        self.assertGreater(acc_count1, 0)
        self.assertGreater(con_count1, 0)
        self.assertGreater(opp_count1, 0)

        # Run 2: Idempotency check (no new records should be added)
        pipeline.run()

        acc_count2 = db_manager.get_record_count("sf_accounts")
        con_count2 = db_manager.get_record_count("sf_contacts")
        opp_count2 = db_manager.get_record_count("sf_opportunities")

        self.assertEqual(acc_count1, acc_count2)
        self.assertEqual(con_count1, con_count2)
        self.assertEqual(opp_count1, opp_count2)

    def test_04_field_history_change_tracking(self):
        # 1. Modify an account in the mock data source
        mock_file = os.path.join(os.path.dirname(__file__), "salesforce_mock_data.json")
        with open(mock_file, "r") as f:
            data = json.load(f)

        target_account = data["Account"][0]
        acc_id = target_account["Id"]
        old_rev = target_account["AnnualRevenue"]
        new_rev = 99999999.0
        target_account["AnnualRevenue"] = new_rev

        with open(mock_file, "w") as f:
            json.dump(data, f, indent=2)

        # 2. Run pipeline to sync the change
        pipeline = SalesforceETLPipeline()
        pipeline.run()

        # 3. Verify sf_field_history recorded the change
        with pipeline.db_manager.engine.connect() as conn:
            from sqlalchemy import select
            stmt = select(sf_field_history).where(
                sf_field_history.c.record_id == acc_id,
                sf_field_history.c.field_name == "annual_revenue"
            )
            history_rows = conn.execute(stmt).fetchall()

        self.assertGreater(len(history_rows), 0, "Expected a field history record for modified revenue")
        latest_diff = history_rows[-1]._mapping
        self.assertEqual(latest_diff["object_type"], "Account")
        self.assertEqual(latest_diff["field_name"], "annual_revenue")
        self.assertIn("99999999", str(latest_diff["new_value"]))

    def test_05_sync_history_run_logging(self):
        pipeline = SalesforceETLPipeline()
        pipeline.run()

        with pipeline.db_manager.engine.connect() as conn:
            from sqlalchemy import select
            stmt = select(sf_sync_history).order_by(sf_sync_history.c.id.desc()).limit(1)
            last_run = conn.execute(stmt).fetchone()

        self.assertIsNotNone(last_run)
        mapping = last_run._mapping
        self.assertEqual(mapping["status"], "SUCCESS")
        self.assertGreater(mapping["accounts_synced"], 0)

    def test_06_webhook_notification(self):
        notifier = WebhookNotifier("http://127.0.0.1:8002/webhook")
        success = notifier.send_notification(
            status="SUCCESS",
            metrics={
                "status": "SUCCESS",
                "duration_seconds": 1.25,
                "accounts_synced": 8,
                "contacts_synced": 13,
                "opportunities_synced": 11,
                "history_changes_logged": 2
            }
        )
        self.assertTrue(success)
        self.assertGreater(len(received_webhooks), 0)
        self.assertEqual(received_webhooks[-1]["status"], "SUCCESS")

    def test_07_bulk_api_query(self):
        """Tests Salesforce Bulk API 2.0 job creation, polling, CSV parsing, and cleanup."""
        client = SalesforceClient(
            instance_url="http://127.0.0.1:8001",
            auth_method="password",
            use_mock=True
        )
        client.authenticate()
        records = client.bulk_query_all("SELECT Id, Name, Industry, AnnualRevenue FROM Account")
        self.assertIsInstance(records, list)
        self.assertGreater(len(records), 0)
        first = records[0]
        self.assertIn("Id", first)
        self.assertIn("Name", first)
        self.assertIsNotNone(first["Id"])

    def test_08_bulk_api_pipeline_sync(self):
        """Tests full end-to-end pipeline run using Salesforce Bulk API 2.0 extraction."""
        pipeline = SalesforceETLPipeline(use_bulk_api=True)
        self.assertTrue(pipeline.use_bulk_api)
        metrics = pipeline.run()
        self.assertEqual(metrics["status"], "SUCCESS")
        self.assertGreater(metrics["accounts_synced"], 0)
        self.assertGreater(metrics["contacts_synced"], 0)
        self.assertGreater(metrics["opportunities_synced"], 0)

if __name__ == "__main__":
    unittest.main()
