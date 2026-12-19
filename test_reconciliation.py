"""Compare independent fixtures on SQLite or an isolated PostgreSQL schema per test."""

import os
import tempfile
import unittest
import uuid
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

import web_server as studio
from db import DatabaseManager, sf_accounts, sf_contacts, sf_opportunities
from pipeline import transform_opportunity
from salesforce_client import SalesforceClient

URL = "/api/reconcile/opportunities"
STAMP = datetime(2026, 12, 1, tzinfo=timezone.utc)


def opportunity(i, **changes):
    row = dict(
        Id=f"006{i:012d}AAA",
        AccountId=None,
        Name="Private opportunity",
        StageName="Proposal",
        Amount=100.0,
        Probability=60,
        CloseDate="2026-12-21",
        CreatedDate="2026-12-01T00:00:00Z",
        LastModifiedDate="2026-12-01T00:00:00.000+0000",
    )
    return dict(row, **changes)


def page(*rows, **changes):
    return dict({"totalSize": len(rows), "done": True, "records": list(rows)}, **changes)


class ReconciliationTests(unittest.TestCase):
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

    def setUp(self):
        url = self.isolated_url()
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "DATABASE_URL": url,
                    "USE_MOCK_SALESFORCE": "true",
                    "STUDIO_ADMIN_PASSWORD": "sample-admin",
                    "STUDIO_VIEWER_PASSWORD": "sample-viewer",
                    "SALESFORCE_API_VERSION": "v59.0",
                },
            )
        )
        self.enterContext(patch.object(studio, "current", None))
        self.enterContext(patch.object(studio, "active_jobs", {}))
        self.client = self.enterContext(TestClient(studio.app))
        self.client.auth = ("admin", "sample-admin")
        self.original_pages = SalesforceClient.query_pages
        self.pages = self.enterContext(patch.object(SalesforceClient, "query_pages", autospec=True))
        self.db = studio.connections().db
        self.addCleanup(self.db.engine.dispose)

    def seed(self, *numbers):
        with self.db.engine.begin() as conn:
            conn.execute(
                sf_opportunities.insert(),
                [
                    dict(
                        id=f"006{i:012d}AAA",
                        name="Private opportunity",
                        account_id=None,
                        stage_name="Proposal",
                        amount="100.00",
                        probability=60.0,
                        close_date="2026-12-21",
                        created_date=STAMP,
                        last_modified_date=STAMP,
                        raw_data="omitted",
                    )
                    for i in numbers
                ],
            )

    def check(self, *pages, key="opportunities"):
        self.pages.return_value = iter(pages)
        return self.client.post(f"/api/reconcile/{key}", json={})

    def test_equal_counts_do_not_hide_swapped_ids_or_changes(self):
        self.seed(1, 2, 3, 4, 5)
        first = page(
            opportunity(1),
            opportunity(2, Amount=125),
            totalSize=5,
            done=False,
            nextRecordsUrl="/services/data/v59.0/query/next",
        )
        last = page(
            opportunity(3, LastModifiedDate="2026-12-02T00:00:00Z"),
            opportunity(4, LastModifiedDate="2026-11-30T00:00:00Z"),
            opportunity(6),
            totalSize=5,
        )
        statements = []
        event.listen(
            self.db.engine, "before_cursor_execute", lambda c, cur, sql, *rest: statements.append(sql)
        )
        report = self.check(first, last).json()
        self.assertTrue(report["use_mock"])
        self.assertEqual(report["source_rows"], report["database_rows"])
        self.assertEqual(
            report["counts"],
            dict(matched=1, missing=1, not_visible=1, source_newer=1, database_newer=1, different=1),
        )
        self.assertEqual(report["samples"]["missing"][0]["id"], opportunity(6)["Id"])
        self.assertEqual(report["samples"]["not_visible"][0]["id"], opportunity(5)["Id"])
        self.assertEqual(
            report["samples"]["different"], [{"id": opportunity(2)["Id"], "fields": ["amount"]}]
        )
        self.assertNotIn("Private opportunity", str(report))
        self.assertEqual(self.check(first, last).json()["samples"], report["samples"])
        self.assertTrue(statements)
        for stmt in statements:
            self.assertTrue(
                stmt.startswith("SELECT") or stmt == "SET LOCAL statement_timeout = '10s'", stmt
            )

    def test_account_revenue_and_address_comparison(self):
        key = "001000000000001AAA"
        with self.db.engine.begin() as conn:
            conn.execute(
                sf_accounts.insert().values(
                    id=key,
                    name="Sample",
                    annual_revenue="23000.20",
                    billing_city="Private location",
                    created_date=STAMP,
                    last_modified_date=STAMP,
                )
            )
        row = dict(
            Id=key,
            Name="Sample",
            Type=None,
            Industry=None,
            AnnualRevenue=23000.2,
            Phone=None,
            Website=None,
            BillingCity="Private location",
            BillingState=None,
            BillingCountry=None,
            CreatedDate=STAMP.isoformat(),
            LastModifiedDate=STAMP.isoformat(),
        )
        report = self.check(page(row), key="accounts").json()
        self.assertEqual(report["object"], "accounts")
        self.assertEqual(report["counts"]["matched"], 1)
        self.assertTrue(self.pages.call_args.args[1].endswith(" FROM Account"))
        row.update(AnnualRevenue=23000.21, BillingCity=None)
        report = self.check(page(row), key="accounts").json()
        self.assertEqual(
            report["samples"]["different"], [{"id": key, "fields": ["annual_revenue", "billing_city"]}]
        )
        self.assertNotIn("Private location", str(report))
        del row["Website"]
        self.assertEqual(self.check(page(row), key="accounts").status_code, 409)

    def test_contact_relationship_and_email_visible_only_as_field_names(self):
        key = "003000000000001AAA"
        with self.db.engine.begin() as conn:
            conn.execute(
                sf_contacts.insert().values(
                    id=key,
                    last_name="Example",
                    email="old@example.invalid",
                    created_date=STAMP,
                    last_modified_date=STAMP,
                )
            )
        row = dict(
            Id=key,
            AccountId=None,
            FirstName=None,
            LastName="Example",
            Title=None,
            Phone=None,
            Email="old@example.invalid",
            CreatedDate=STAMP.isoformat(),
            LastModifiedDate=STAMP.isoformat(),
        )
        report = self.check(page(row), key="contacts").json()
        self.assertEqual(report["object"], "contacts")
        self.assertEqual(report["counts"]["matched"], 1)
        self.assertTrue(self.pages.call_args.args[1].endswith(" FROM Contact"))
        row.update(Email="new@example.invalid", AccountId="001000000000002AAA")
        report = self.check(page(row), key="contacts").json()
        self.assertEqual(
            report["samples"]["different"], [{"id": key, "fields": ["account_id", "email"]}]
        )
        self.assertNotIn("@example.invalid", str(report))
        self.assertNotIn(row["AccountId"], str(report))
        del row["Email"]
        self.assertEqual(self.check(page(row), key="contacts").status_code, 409)

    def test_money_rounds_identically_on_write_and_compare(self):
        rows = [opportunity(1, Amount=110.125), opportunity(2, Amount=110.135)]
        self.db.upsert_records_with_history(
            sf_opportunities, "Opportunity", [transform_opportunity(row) for row in rows]
        )
        with self.db.engine.connect() as conn:
            amounts = conn.scalars(select(sf_opportunities.c.amount).order_by(sf_opportunities.c.id))
            self.assertEqual([str(value) for value in amounts], ["110.12", "110.14"])
        self.assertEqual(self.check(page(*rows)).json()["counts"]["matched"], 2)

    def test_postgres_locked_table_times_out_and_recovers(self):
        if self.db.is_sqlite:
            self.skipTest("Requires PostgreSQL statement_timeout")
        self.seed(1)
        codes = []
        event.listen(
            self.db.engine,
            "handle_error",
            lambda context: codes.append(getattr(context.original_exception, "pgcode", None)),
        )
        with self.db.engine.begin() as blocker:
            blocker.exec_driver_sql("LOCK TABLE sf_opportunities IN ACCESS EXCLUSIVE MODE")
            response = self.check(page(opportunity(1)))
        self.assertEqual(codes, ["57014"])  # query canceled, not lock_timeout (55P03)
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("counts", response.json())
        self.assertNotIn("sf_opportunities", response.text)
        retry = self.check(page(opportunity(1)))
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(retry.json()["counts"]["matched"], 1)

    def test_rest_cursor_and_interrupted_page(self):
        self.seed(1, 2)
        self.pages.side_effect = self.original_pages
        first = page(
            opportunity(1), totalSize=2, done=False, nextRecordsUrl="/services/data/v59.0/query/next"
        )
        last = page(opportunity(2), totalSize=2)
        replies = [Mock(status_code=200, json=Mock(return_value=data)) for data in (first, last)]
        with (
            patch.object(SalesforceClient, "authenticate"),
            patch("requests.Session.get", side_effect=replies) as get,
        ):
            report = self.check().json()
        self.assertEqual(report["counts"]["matched"], 2)
        self.assertTrue(get.call_args.args[0].endswith("/query/next"))
        with (
            patch.object(SalesforceClient, "authenticate"),
            patch("requests.Session.get", side_effect=[replies[0], TimeoutError()]),
        ):
            reply = self.check()
        self.assertEqual(reply.status_code, 502)
        self.assertNotIn("counts", reply.json())

    def test_partial_sync_and_other_success_cannot_hide_missing_records(self):
        self.seed(1)
        self.db.log_sync_run("FAILED", STAMP, STAMP, opportunities_synced=1)
        result = self.check(page(opportunity(1), opportunity(2))).json()
        self.assertEqual(result["counts"]["missing"], 1)
        self.db.log_sync_run("SUCCESS", STAMP, STAMP, accounts_synced=2)
        self.assertEqual(
            self.check(page(opportunity(1), opportunity(2))).json()["counts"], result["counts"]
        )

    def test_incomplete_input_never_returns_a_comparison(self):
        one = opportunity(1)
        incomplete = page(one, totalSize=2, done=False, nextRecordsUrl="/services/data/v59.0/query/next")
        for pages in (
            [page(one, one)],
            [page(one, done=False, totalSize=2)],
            [page(one, totalSize=2)],
            [page({k: v for k, v in one.items() if k != "Amount"})],
            [page(one, done=None)],
            [incomplete],
            [incomplete, page(one, totalSize=2)],
            [incomplete, page(opportunity(2), totalSize=3)],
            [page(one, totalSize=10001)],
        ):
            with self.subTest(pages=pages):
                reply = self.check(*pages)
                self.assertEqual(reply.status_code, 409)
                self.assertNotIn("counts", reply.json())
        self.pages.side_effect = TimeoutError("sensitive source error")
        reply = self.check()
        self.assertEqual(reply.status_code, 502)
        self.assertNotIn("sensitive", reply.text)

    def test_admin_only_and_never_bootstraps_schema(self):
        for key in ("accounts", "contacts", "opportunities"):
            url = f"/api/reconcile/{key}"
            self.assertEqual(self.client.post(url, json={}, auth=None).status_code, 401)
            self.assertEqual(
                self.client.post(url, json={}, auth=("viewer", "sample-viewer")).status_code, 403
            )
        self.assertEqual(self.check(key="unsupported").status_code, 404)
        with patch.object(studio, "current", None), patch.object(studio, "connections") as init:
            self.assertEqual(self.check().status_code, 409)
            init.assert_not_called()
        self.pages.assert_not_called()

    def test_another_admin_changes_login_on_the_same_host(self):
        old = self.client.get("/api/overview").json()["connection_id"]
        changed = self.client.post("/api/connection/save", json={"salesforce": {"username": "new-user"}})
        self.assertEqual(changed.status_code, 200)
        stale = self.client.post(URL, json={}, headers={"X-Studio-Connection": old})
        self.assertEqual(stale.status_code, 409)
        self.pages.assert_not_called()
        new = self.client.get("/api/overview").json()["connection_id"]
        self.assertNotEqual(new, old)
        self.assertEqual(self.check(page()).json()["connection_id"], new)

    def test_overlapping_sync_or_configuration_change_discards_result(self):
        def overlap(*args):
            self.db.log_sync_run("SUCCESS", STAMP, STAMP)
            yield page()

        self.pages.side_effect = overlap
        self.assertEqual(self.check().status_code, 409)

        def reconfigure(*args):
            studio.current = studio.Connections(studio.current.salesforce, self.db)
            yield page()

        self.pages.side_effect = reconfigure
        self.assertEqual(self.check().status_code, 409)
        self.pages.side_effect = None
        self.pages.reset_mock()
        self.db.log_sync_run("RUNNING", STAMP, None)
        self.assertEqual(self.check().status_code, 409)
        self.pages.assert_not_called()

    def test_empty_and_bounded_samples(self):
        answer = self.check(page()).json()
        self.assertEqual(answer["source_rows"], 0)
        self.assertEqual(answer["samples"], {})
        self.seed(1, 2, 3, 4)
        answer = self.check(page()).json()
        self.assertEqual(answer["counts"]["not_visible"], 4)
        self.assertEqual(len(answer["samples"]["not_visible"]), 3)
        with patch("reconciliation.ROW_LIMIT", 3):
            self.assertEqual(self.check(page()).status_code, 409)
