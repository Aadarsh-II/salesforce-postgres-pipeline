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
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

import requests

import mock_salesforce_api as mock_api
from db import sf_accounts, sf_field_history, sf_sync_history
from pipeline import SalesforceETLPipeline, transform_account
from reconciliation import compare_object
from salesforce_client import SalesforceClient
from seed_data import seed_mock_file
from webhook import WebhookNotifier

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
        cls.scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.scratch.cleanup)
        cls.fixture = os.path.join(cls.scratch.name, "mock.json")
        cls.data = seed_mock_file(cls.fixture)
        cls.enterClassContext(patch.object(mock_api, "DATA_FILE", cls.fixture))

        def serve(handler):
            httpd = HTTPServer(("127.0.0.1", 0), handler)
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            cls.addClassCleanup(httpd.server_close)
            cls.addClassCleanup(httpd.shutdown)
            return f"http://127.0.0.1:{httpd.server_port}"

        cls.source = serve(mock_api.MockSalesforceHandler)
        cls.webhook = serve(WebhookTestHandler)
        url = os.getenv("TEST_DATABASE_URL", "sqlite:///" + cls.scratch.name + "/test.db")
        cls.enterClassContext(
            patch.dict(
                os.environ,
                {
                    "DATABASE_URL": url,
                    "WEBHOOK_URL": "",
                    "BATCH_SIZE": "3",
                    "SALESFORCE_INSTANCE_URL": cls.source,
                    "USE_MOCK_SALESFORCE": "true",
                    "AUTH_METHOD": "password",
                    "USE_BULK_API": "false",
                },
            )
        )

    def test_01_oauth_authentication(self):
        client = SalesforceClient(instance_url=self.source, use_mock=True)
        client.authenticate()
        self.assertIsNotNone(client.access_token)
        self.assertTrue(client.access_token.startswith("00D"))

    def test_02_soql_account_query(self):
        client = SalesforceClient(instance_url=self.source, use_mock=True)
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
        self.assertEqual(pipeline.run()["history_changes_logged"], 0)
        self.assertEqual(SalesforceETLPipeline(use_bulk_api=True).run()["history_changes_logged"], 0)
        if os.environ["DATABASE_URL"].startswith("postgresql"):
            self.assertEqual(db_manager.engine.dialect.name, "postgresql")

        acc_count2 = db_manager.get_record_count("sf_accounts")
        con_count2 = db_manager.get_record_count("sf_contacts")
        opp_count2 = db_manager.get_record_count("sf_opportunities")

        self.assertEqual(acc_count1, acc_count2)
        self.assertEqual(con_count1, con_count2)
        self.assertEqual(opp_count1, opp_count2)

        # Reconcile the Bulk-loaded destination with a separate REST read.
        client = SalesforceClient(instance_url=self.source, use_mock=True)
        with client.session:
            for key, total in (
                ("accounts", acc_count2),
                ("contacts", con_count2),
                ("opportunities", opp_count2),
            ):
                with self.subTest(object_key=key):
                    report = compare_object(client, db_manager, key)
                    self.assertEqual(report["counts"]["matched"], total)
                    self.assertEqual(report["samples"], {})

    def test_04_field_history_change_tracking(self):
        # 1. Modify an account in the mock data source
        SalesforceETLPipeline().run()
        mock_file = self.fixture
        with open(mock_file, "r") as f:
            data = json.load(f)

        target_account = data["Account"][0]
        acc_id = target_account["Id"]
        new_rev = 99999999.0
        target_account["AnnualRevenue"] = new_rev

        with open(mock_file, "w") as f:
            json.dump(data, f, indent=2)

        # 2. Run pipeline to sync the change
        pipeline = SalesforceETLPipeline()
        self.assertEqual(pipeline.run()["history_changes_logged"], 1)

        # 3. Verify sf_field_history recorded the change
        with pipeline.db_manager.engine.connect() as conn:
            from sqlalchemy import select

            stmt = (
                select(sf_field_history)
                .where(
                    sf_field_history.c.record_id == acc_id,
                    sf_field_history.c.field_name == "annual_revenue",
                )
                .order_by(sf_field_history.c.id)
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
        notifier = WebhookNotifier(self.webhook + "/webhook")
        success = notifier.send_notification(
            status="SUCCESS",
            metrics={
                "status": "SUCCESS",
                "duration_seconds": 1.25,
                "accounts_synced": 8,
                "contacts_synced": 13,
                "opportunities_synced": 11,
                "history_changes_logged": 2,
            },
        )
        self.assertTrue(success)
        self.assertGreater(len(received_webhooks), 0)
        self.assertEqual(received_webhooks[-1]["status"], "SUCCESS")

    def test_07_bulk_api_query(self):
        """Tests Salesforce Bulk API 2.0 job creation, polling, CSV parsing, and cleanup."""
        client = SalesforceClient(instance_url=self.source, auth_method="password", use_mock=True)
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

    def test_09_overlapping_writers_and_stale_page(self):
        manager = SalesforceETLPipeline().db_manager
        self.addCleanup(manager.engine.dispose)
        manager.init_schema()
        sample = {
            "Id": "001999999999999AAA",
            "Name": "Fresh",
            "LastModifiedDate": "2026-04-01T00:00:00.000+0000",
        }

        def write(row):
            return manager.upsert_records_with_history(sf_accounts, "Account", [transform_account(row)])

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(write, [sample, sample]))
        self.assertEqual(sum(changes for _, changes in results), 1)
        self.assertEqual(
            write(dict(sample, Name="Old", LastModifiedDate="2026-01-01T00:00:00Z")), (0, 0)
        )

    def test_10_mock_service_owns_mutations_and_created_ids(self):
        requests.post(self.source + "/mock/seed", timeout=5).raise_for_status()
        change = requests.post(self.source + "/mock/mutate", timeout=5).json()
        client = SalesforceClient(use_mock=True, instance_url=self.source)
        self.addCleanup(client.session.close)
        account = next(client.query("SELECT Id, AnnualRevenue FROM Account"))
        self.assertEqual(
            (account["Id"], account["AnnualRevenue"]), (change["record_id"], change["new_value"])
        )
        runner = SalesforceETLPipeline()
        self.addCleanup(runner.db_manager.engine.dispose)
        runner.run(objects=["accounts"])
        counts = requests.post(self.source + "/mock/seed", timeout=5).json()
        replay = runner.run(objects=["accounts"])
        self.assertEqual(replay["accounts_synced"], counts["accounts_count"])
        created = requests.post(
            self.source + "/services/data/v59.0/sobjects/Account", json={"Name": "Sample"}, timeout=5
        )
        self.assertEqual(created.status_code, 201)
        self.assertEqual(len(created.json()["id"]), 18)


if __name__ == "__main__":
    unittest.main()
