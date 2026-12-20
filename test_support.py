"""Disposable database per test, including on PostgreSQL CI."""

import os
import tempfile
import unittest
import uuid

from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from db import DatabaseManager


class IsolatedDatabaseTest(unittest.TestCase):
    def isolated_url(self):
        test_url = os.environ.get("TEST_DATABASE_URL")
        if not test_url:
            tmp = self.enterContext(tempfile.TemporaryDirectory())
            return "sqlite:///" + tmp + "/test.db"

        # Other integration tests use public. Never lock or clear their tables.
        url = make_url(test_url)
        self.assertEqual(url.get_backend_name(), "postgresql")
        admin = DatabaseManager(url)
        self.addCleanup(admin.engine.dispose)
        schema = "reconcile_" + uuid.uuid4().hex
        with admin.engine.begin() as conn:
            conn.execute(CreateSchema(schema))

        def cleanup():
            with admin.engine.begin() as conn:
                conn.execute(DropSchema(schema, cascade=True))

        self.addCleanup(cleanup)
        # A longer lock timeout bounds the test if the shorter statement timeout regresses.
        options = f"-csearch_path={schema} -clock_timeout=15000"
        return url.update_query_dict({"options": options}).render_as_string(hide_password=False)
