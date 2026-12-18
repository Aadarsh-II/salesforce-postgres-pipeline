"""Unit tests for the FastAPI Web Server and React UI Studio endpoints."""

import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import web_server
from web_server import app


class TestWebServerAndUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = cls.enterClassContext(tempfile.TemporaryDirectory())
        url = os.getenv("TEST_DATABASE_URL", "sqlite:///" + root + "/test.db")
        cls.enterClassContext(
            patch.dict(
                os.environ,
                {
                    "DATABASE_URL": url,
                    "STUDIO_ADMIN_PASSWORD": "test-only",
                    "STUDIO_SQL_ENABLED": "true",
                    "STUDIO_VIEWER_PASSWORD": "viewer-only",
                    "WEBHOOK_URL": "",
                    "USE_MOCK_SALESFORCE": "true",
                    "AUTH_METHOD": "password",
                },
            )
        )
        cls.enterClassContext(patch.object(web_server, "current", None))
        manager = web_server.connections().db
        manager.init_schema()
        cls.addClassCleanup(manager.engine.dispose)
        cls.client = cls.enterClassContext(TestClient(app))
        cls.client.auth = ("admin", "test-only")

    def test_index_serves_react_shell(self):
        """Verify the index route serves the React 18 HTML shell."""
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn('<div id="root"></div>', r.text)
        self.assertIn("/static/app.jsx", r.text)
        self.assertIn("react.production.min.js", r.text)

    def test_static_app_jsx_served_with_gzip_support(self):
        """Verify app.jsx is served and supports gzip compression."""
        r = self.client.get("/static/app.jsx", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("ReactDOM.createRoot", r.text)
        # Content length is >80KB, so GZipMiddleware applies
        self.assertEqual(r.headers.get("content-encoding"), "gzip")

    def test_api_overview(self):
        """Verify the overview endpoint returns counts and connector info."""
        r = self.client.get("/api/overview")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertIn("counts", data)
        self.assertIn("salesforce", data)
        self.assertIn("database", data)

    def test_api_connection_status(self):
        """Verify connection status returns non-secret settings."""
        r = self.client.get("/api/connection/status")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertIn("salesforce", data)
        self.assertIn("database", data)
        self.assertIn("use_bulk_api", data["salesforce"])

    def test_api_sql_schema(self):
        """Verify sql schema endpoint returns registered tables."""
        r = self.client.get("/api/sql/schema")
        self.assertEqual(r.status_code, 200)
        tables = r.json().get("tables", [])
        self.assertTrue(len(tables) > 0)
        table_names = [t["table_name"] for t in tables]
        self.assertIn("sf_accounts", table_names)

    def test_api_sql_execute_select(self):
        """Verify read-only SQL queries can be executed."""
        r = self.client.post(
            "/api/sql/execute", json={"query": "SELECT id, name, industry FROM sf_accounts LIMIT 5"}
        )
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data.get("success"))
        self.assertIn("columns", data)
        self.assertIn("rows", data)
        self.assertIn("execution_time_ms", data)

    def test_api_sql_execute_blocks_dangerous(self):
        """Verify destructive SQL statements are rejected with 403 Forbidden."""
        r = self.client.post("/api/sql/execute", json={"query": "DROP TABLE sf_accounts"})
        self.assertEqual(r.status_code, 403)
        self.assertIn("blocked for safety", r.json().get("detail", ""))

    def test_api_job_history(self):
        """Verify job history returns run records."""
        r = self.client.get("/api/jobs/history")
        self.assertEqual(r.status_code, 200)
        self.assertIn("runs", r.json())


if __name__ == "__main__":
    unittest.main()
