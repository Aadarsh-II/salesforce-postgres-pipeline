"""Integration boundaries that previously returned false successes."""

import json
import os
import re
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from requests import Response
from sqlalchemy import select
from sqlalchemy.engine import make_url

import web_server as studio
from db import DatabaseManager, sf_accounts, sf_sync_history
from pipeline import SalesforceETLPipeline, transform_account
from settings import SalesforceConfig

ROOT = Path(__file__).parent


def snapshot(number, month=1, revenue=100.0):
    return {
        "Id": f"001{number:012d}AAA",
        "Name": "Test",
        "LastModifiedDate": f"2026-{month:02d}-01T00:00:00.000+0000",
        "AnnualRevenue": revenue,
    }


class DataIntegrity(unittest.TestCase):
    def setUp(self):
        scratch = self.enterContext(tempfile.TemporaryDirectory())
        self.db = DatabaseManager("sqlite:///" + scratch + "/sample.db")
        self.db.init_schema()
        self.addCleanup(self.db.engine.dispose)

    def write(self, *rows):
        return self.db.upsert_records_with_history(
            sf_accounts, "Account", [transform_account(r) for r in rows]
        )

    def test_fixtures_fit_schema_and_references(self):
        data = json.loads((ROOT / "salesforce_mock_data.json").read_text())
        keys = [r["Id"] for rows in data.values() for r in rows]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertTrue(all(len(k) == 18 for k in keys))
        accounts = {r["Id"] for r in data["Account"]}
        for row in data["Opportunity"] + data["Contact"]:
            self.assertIn(row["AccountId"], accounts)

    def test_stale_snapshot_and_numeric_representation(self):
        self.assertEqual(self.write(snapshot(1, 3)), (1, 1))
        self.assertEqual(self.write(snapshot(1, 3, "100.00")), (1, 0))
        self.assertEqual(self.write(snapshot(1, 1, 200)), (0, 0))
        self.assertEqual(self.write(snapshot(1, 4, 100.01)), (1, 1))
        self.assertEqual(self.db.get_record_count("sf_field_history"), 2)

    def test_two_writers_record_one_creation(self):
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(self.write, [snapshot(1), snapshot(1)]))
        self.assertEqual(sum(diffs for _, diffs in results), 1)

    def test_nulls_and_literal_text_match_between_rest_and_csv(self):
        self.assertEqual(self.write(dict(snapshot(3), Type=None, Industry="null")), (1, 1))
        self.assertEqual(self.write(dict(snapshot(3), Type="", Industry="null")), (1, 0))
        self.assertEqual(self.write(dict(snapshot(3), Type="", Industry=None)), (1, 1))

    def test_streaming_failure_preserves_committed_batch_counts(self):
        runner = SalesforceETLPipeline(manager=self.db, config=SalesforceConfig())
        runner.batch_size = 2

        def source(query):
            yield snapshot(1)
            yield snapshot(2)
            self.assertEqual(self.db.get_record_count("sf_accounts"), 2)
            with self.db.engine.connect() as conn:
                checkpoint = conn.execute(select(sf_sync_history)).one()
                self.assertEqual((checkpoint.status, checkpoint.accounts_synced), ("RUNNING", 2))
            raise RuntimeError("page unavailable")

        runner.sf_client.query = source
        runner.sf_client.authenticate = Mock()
        runner.notifier = Mock()
        with self.assertRaisesRegex(RuntimeError, "page unavailable"):
            runner.run()
        with self.db.engine.connect() as conn:
            run = conn.execute(select(sf_sync_history)).one()
        self.assertEqual((run.status, run.accounts_synced, run.history_changes_logged), ("FAILED", 2, 2))
        runner.notifier.send_notification.assert_called_once()

    def test_secondary_failures_do_not_hide_primary_error(self):
        runner = SalesforceETLPipeline(manager=self.db, config=SalesforceConfig())
        runner.sf_client.authenticate = Mock(side_effect=RuntimeError("source offline"))
        runner.notifier.send_notification = Mock(side_effect=RuntimeError("alert offline"))
        with patch.object(self.db, "log_sync_run", side_effect=[1, RuntimeError("log offline")]):
            with self.assertRaisesRegex(RuntimeError, "source offline"):
                runner.run()
        runner.notifier.send_notification.assert_called_once()

    def test_optional_env_defaults_and_auth_case(self):
        with patch.dict(
            os.environ, {"USE_BULK_API": "", "AUTH_METHOD": "JWT", "SALESFORCE_API_VERSION": ""}
        ):
            config = SalesforceConfig.from_env()
        self.assertEqual(
            (config.use_bulk_api, config.auth_method, config.api_version), (False, "jwt", "v59.0")
        )

    def test_login_after_token_expiry(self):
        client = SalesforceConfig(use_mock=False).client()
        login = Response()
        login.status_code = 200
        login._content = b'{"access_token":"test","instance_url":"https://example.invalid"}'
        expired = Response()
        expired.status_code = 401
        page = Response()
        page.status_code = 200
        page._content = b'{"records":[{"Name":"Test"}],"done":true}'
        with patch.object(client.session, "send", side_effect=[login, expired, login, page]) as send:
            self.assertEqual(list(client.query("SELECT Name FROM Account")), [{"Name": "Test"}])
        renewal = send.call_args_list[2].args[0]
        self.assertNotIn("Authorization", renewal.headers)
        self.assertEqual(renewal.headers["Content-Type"], "application/x-www-form-urlencoded")

    def test_auth_uses_form_on_every_login(self):
        client = SalesforceConfig(use_mock=False, auth_method="jwt").client()
        client._generate_jwt_assertion = Mock(return_value="dummy")
        response = Response()
        response.status_code = 200
        response._content = b'{"access_token":"dummy","instance_url":"https://example.invalid"}'
        with patch.object(client.session, "send", return_value=response) as send:
            client.authenticate()
            client.authenticate()
        for call in send.call_args_list:
            req = call.args[0]
            self.assertEqual(req.headers["Content-Type"], "application/x-www-form-urlencoded")
            self.assertNotIn("Authorization", req.headers)
            self.assertIn("jwt-bearer", req.body)


class StudioIntegration(unittest.TestCase):
    def setUp(self):
        scratch = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "DATABASE_URL": os.getenv(
                        "TEST_DATABASE_URL", "sqlite:///" + scratch + "/studio.db"
                    ),
                    "STUDIO_ADMIN_PASSWORD": "local-test",
                    "STUDIO_SQL_ENABLED": "true",
                    "STUDIO_VIEWER_PASSWORD": "local-viewer",
                    "USE_MOCK_SALESFORCE": "true",
                    "AUTH_METHOD": "password",
                    "WEBHOOK_URL": "",
                },
            )
        )
        self.enterContext(patch.object(studio, "current", None))
        self.enterContext(patch.object(studio, "active_jobs", {}))
        self.manager = studio.connections().db
        self.addCleanup(self.manager.engine.dispose)
        self.manager.init_schema()
        self.client = self.enterContext(TestClient(studio.app))
        self.client.auth = ("admin", "local-test")

    def test_viewer_and_anonymous_permissions(self):
        self.assertEqual(self.client.get("/api/overview", auth=None).status_code, 401)
        self.client.auth = ("viewer", "local-viewer")
        self.assertEqual(self.client.get("/api/overview").status_code, 200)
        self.assertEqual(self.client.post("/api/jobs/run", json={}).status_code, 403)
        self.assertEqual(self.client.post("/api/connection/save", json={}).status_code, 403)
        self.assertEqual(self.client.post("/api/mock/seed", json={}).status_code, 403)

    def test_query_console_can_be_disabled(self):
        with patch.dict(os.environ, {"STUDIO_SQL_ENABLED": "false"}):
            self.assertFalse(self.client.get("/api/overview").json()["sql_enabled"])
            self.assertEqual(self.client.get("/api/sql/schema").status_code, 403)
            self.assertEqual(
                self.client.post("/api/sql/execute", json={"query": "SELECT 1"}).status_code, 403
            )

    def test_connection_round_trip_is_atomic(self):
        before = studio.connections()
        config = self.client.get("/api/connection/status").json()
        self.assertNotIn("database_url", config["database"])
        self.assertNotIn("password", config["database"])
        with patch("web_server.DatabaseManager", side_effect=RuntimeError("offline")):
            update = {
                "salesforce": {"use_bulk_api": True},
                "database": {"database_url": "postgresql://localhost/test"},
            }
            self.assertFalse(
                self.client.post("/api/connection/test-db", json=update["database"]).json()["success"]
            )
            self.assertEqual(self.client.post("/api/connection/save", json=update).status_code, 422)
            self.assertIs(studio.connections(), before)
            update["database"] = {}
            self.assertEqual(self.client.post("/api/connection/save", json=update).status_code, 200)
        self.assertIs(studio.connections().db, before.db)
        self.assertTrue(studio.connections().salesforce.use_bulk_api)

    def test_destination_errors_do_not_switch_dialect(self):
        with patch("db.create_engine", side_effect=RuntimeError("driver error")) as engine:
            with self.assertRaisesRegex(RuntimeError, "driver error"):
                DatabaseManager("postgresql://localhost/test")
            engine.assert_called_once()
            self.assertEqual(engine.call_args.args[0].drivername, "postgresql+psycopg2")

    def test_field_edits_keep_password_and_masks_are_rejected(self):
        old = Mock(db_url=make_url("postgresql://user:fake@localhost/test"), is_sqlite=False)
        with patch("web_server.DatabaseManager") as build:
            studio.db_candidate(studio.DatabaseConfig(database="other"), old)
            self.assertEqual(build.call_args.args[0].password, "fake")
            with self.assertRaises(ValueError):
                studio.db_candidate(
                    studio.DatabaseConfig(database_url="postgresql://user:****@localhost/test"), old
                )

    def test_shared_jwt_client_factory(self):
        with (
            patch.dict(os.environ, {"SALESFORCE_JWT_KEY_FILE": "test-file"}),
            patch("settings.SalesforceClient") as factory,
        ):
            factory.return_value.account_count.return_value = 7
            data = {"auth_method": "jwt", "use_mock": False}
            answer = self.client.post("/api/connection/test-salesforce", json=data)
            self.assertEqual(answer.json()["accounts_found"], 7)
            self.assertEqual(factory.call_args.kwargs["auth_method"], "jwt")
            self.assertEqual(factory.call_args.kwargs["jwt_key_file"], "test-file")

    def test_failed_initialization_is_terminal(self):
        with patch("web_server.SalesforceETLPipeline", side_effect=ValueError("invalid")):
            job = self.client.post("/api/jobs/run", json={}).json()["job_id"]
        status = self.client.get("/api/jobs/status/" + job).json()
        self.assertEqual(status["status"], "FAILED")
        self.assertTrue(status["completed_at"])

    def test_sql_templates_and_read_only_scope(self):
        jsx = (ROOT / "static/app.jsx").read_text()
        block = jsx.split("const templates = {")[1].split("  };")[0]
        queries = re.findall(r": \x60([^\x60]+)\x60", block)
        self.assertEqual(len(queries), 6)
        for query in queries:
            result = self.client.post(
                "/api/sql/execute", json={"query": query.replace("\\n", "\n"), "limit": 2}
            )
            self.assertTrue(result.json().get("success"), query)
            self.assertLessEqual(len(result.json()["rows"]), 2)
        ordered = "SELECT 1 AS n UNION ALL SELECT 3 UNION ALL SELECT 2 ORDER BY n DESC LIMIT 1 OFFSET 1;"
        result = self.client.post("/api/sql/execute", json={"query": ordered, "limit": 2})
        self.assertEqual(result.json()["rows"], [[2]])
        for query in (
            "SELECT 1; SELECT 2",
            "SELECT * FROM unknown_table",
            "UPDATE sf_accounts SET name='demo'",
        ):
            self.assertEqual(
                self.client.post("/api/sql/execute", json={"query": query}).status_code, 403
            )

    def test_mock_commands_go_to_the_configured_service(self):
        with patch("web_server.requests.post") as post:
            post.return_value.json.return_value = {"success": True}
            for action in ("seed", "mutate"):
                self.assertTrue(self.client.post("/api/mock/" + action, json={}).json()["success"])
                self.assertEqual(
                    post.call_args.args[0],
                    studio.connections().salesforce.instance_url + "/mock/" + action,
                )
