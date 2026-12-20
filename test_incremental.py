"""Exercise real batch commits and mock HTTP replication across independent runs."""

import os
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from http.server import HTTPServer
from unittest.mock import patch

from requests import Response
from sqlalchemy import select

import mock_salesforce_api as mock
import web_server as studio
from db import (
    DatabaseManager,
    SourceMismatch,
    SyncBusy,
    sf_accounts,
    sf_deletion_events,
    sf_sync_history,
    utc,
    writer,
)
from incremental import retrieve
from pipeline import SalesforceETLPipeline
from salesforce_client import ReplicationWindowError, SalesforceAPIError
from seed_data import generate_crm_data
from settings import SalesforceConfig
from test_support import IsolatedDatabaseTest


class IncrementalTests(IsolatedDatabaseTest):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(mock, "DATA_FILE", tmp + "/data.json"))
        self.enterContext(patch.dict(os.environ, {"WEBHOOK_URL": "", "SYNC_MODE": "incremental"}))
        self.now = datetime(2026, 6, 1, 9, tzinfo=timezone.utc)
        self.enterContext(patch("incremental.clock", side_effect=lambda: self.now))
        data = generate_crm_data(2)
        for rows in data.values():
            for row in rows:
                row["CreatedDate"] = row["LastModifiedDate"] = "2026-05-01T00:00:00Z"
        mock.save_data(data)
        server = self.enterContext(HTTPServer(("127.0.0.1", 0), mock.MockSalesforceHandler))
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.shutdown)
        self.config = SalesforceConfig(instance_url=f"http://127.0.0.1:{server.server_port}")
        self.db = DatabaseManager(self.isolated_url())
        self.addCleanup(self.db.engine.dispose)

    def runner(self, **kwargs):
        return SalesforceETLPipeline(config=self.config, manager=self.db, **kwargs)

    def advance(self, minutes=15):
        self.now += timedelta(minutes=minutes)

    def accounts(self):
        return self.runner().run(objects=["accounts"])

    def cursor(self, name="Account"):
        row = self.db.checkpoint("mock", name)
        return utc(row.covered_until) if row else None

    def edit(self, objects):
        data = mock.load_data()
        for name, field in objects:
            data[name][0][field] = "New value"
            data[name][0]["LastModifiedDate"] = self.now.isoformat()
        mock.save_data(data)

    def test_bulk_baseline_then_idle_then_one_change_per_object(self):
        first = self.runner().run()
        self.assertEqual(first["sync_mode"], "initial")
        self.assertEqual(first["downloaded"], first["changed"])
        self.assertEqual(first["api_requests"], 18)  # two feeds plus four Bulk requests per object
        self.assertFalse(mock.mock_bulk_jobs)
        self.advance()
        idle = self.runner().run()
        self.assertEqual((idle["api_requests"], idle["downloaded"], idle["changed"]), (6, 0, 0))
        self.advance()
        self.edit([("Account", "Name"), ("Contact", "Title"), ("Opportunity", "StageName")])
        result = self.runner().run()
        self.assertEqual((result["api_requests"], result["downloaded"], result["changed"]), (9, 3, 3))
        self.assertEqual(result["history_changes_logged"], 3)
        history = studio.runs(self.db, 1)[0]
        self.assertEqual(
            (history["api_requests"], history["changed"], history["sync_mode"]), (9, 3, "incremental")
        )
        self.advance()
        replay = self.runner().run()
        self.assertEqual(
            (replay["skipped"], replay["changed"], replay["history_changes_logged"]), (3, 0, 0)
        )

    def test_interrupted_batch_replays_without_duplicate_audit(self):
        self.accounts()
        before = self.cursor()
        self.advance()
        data = mock.load_data()
        for row in data["Account"]:
            row.update(Name="Updated", LastModifiedDate=self.now.isoformat())
        mock.save_data(data)
        job = self.runner()
        job.batch_size = 1

        def interrupt(step, message, metrics):
            if metrics["accounts_synced"]:
                raise RuntimeError("Interrupted")

        with self.assertRaisesRegex(RuntimeError, "Interrupted"):
            job.run(objects=["accounts"], progress=interrupt)
        self.assertEqual(self.cursor(), before)
        self.assertEqual(studio.runs(self.db, 1)[0]["accounts_synced"], 1)
        result = self.accounts()
        self.assertEqual((result["changed"], result["skipped"]), (1, 1))
        self.assertEqual(self.db.get_record_count("sf_field_history"), 4)
        self.assertEqual(self.cursor(), self.now)

    def test_preexisting_full_sync_flags_uncertain_deletion_history(self):
        self.runner(mode="full").run(objects=["accounts"])
        data = mock.load_data()
        data["Account"].pop(0)
        mock.save_data(data)
        self.assertTrue(self.accounts()["deletion_gap"])
        self.assertTrue(self.db.checkpoint("mock", "Account").deletion_gap)

    def test_partial_bootstrap_flags_uncertain_deletion_history(self):
        job = self.runner()
        job.batch_size = 1

        def interrupt(step, message, metrics):
            if metrics["accounts_synced"]:
                raise RuntimeError("Interrupted")

        with self.assertRaisesRegex(RuntimeError, "Interrupted"):
            job.run(objects=["accounts"], progress=interrupt)
        self.assertIsNone(self.cursor())
        data = mock.load_data()
        data["Account"].pop(0)
        mock.save_data(data)
        self.advance()
        self.assertTrue(self.accounts()["deletion_gap"])
        self.assertEqual(self.db.get_record_count("sf_accounts"), 2)

    def test_later_deletion_does_not_stall_split_update(self):
        self.accounts()
        start = self.cursor()
        self.advance(10)
        data = mock.load_data()
        key = data["Account"].pop(0)["Id"]
        event = dict(id=key, deletedDate=(start + timedelta(minutes=8)).isoformat())
        data["_deleted"] = {"Account": [event]}
        mock.save_data(data)
        job = self.runner()
        lookup = job.sf_client.changes

        def limited(name, kind, a, b):
            if b - a > timedelta(minutes=5):
                raise ReplicationWindowError("EXCEEDED_ID_LIMIT")
            result = lookup(name, kind, a, b)
            if kind == "updated" and a == start:
                result["ids"] = [key]
            return result

        with patch.object(job.sf_client, "changes", side_effect=limited):
            result = job.run(objects=["accounts"])
        self.assertEqual((result["deletions"], result["skipped"]), (1, 1))
        self.assertEqual(self.cursor(), self.now)
        self.assertEqual(self.db.get_record_count("sf_deletion_events"), 1)

    def test_deletion_after_target_is_logged_by_next_window(self):
        self.accounts()
        self.advance()
        target = self.now
        self.edit([("Account", "Name")])
        job = self.runner()

        def delete_after_discovery(name, fields, ids):
            data = mock.load_data()
            key = data[name].pop(0)["Id"]
            self.advance(1)
            data["_deleted"] = {name: [dict(id=key, deletedDate=self.now.isoformat())]}
            mock.save_data(data)
            return [None]

        with patch.object(job.sf_client, "retrieve", side_effect=delete_after_discovery):
            result = job.run(objects=["accounts"])
        self.assertEqual((result["skipped"], result["deletions"], self.cursor()), (1, 0, target))
        self.assertEqual(self.accounts()["deletions"], 1)
        self.advance()
        self.assertEqual(self.accounts()["deletions"], 0)

    def test_stalled_coverage_does_not_block_other_objects(self):
        self.accounts()
        before = self.cursor()
        self.advance()
        job = self.runner()
        lookup = job.sf_client.changes

        def stalled(name, kind, start, end):
            result = lookup(name, kind, start, end)
            if name == "Account":
                result["latestDateCovered"] = start.isoformat()
            return result

        with patch.object(job.sf_client, "changes", side_effect=stalled):
            job.run(objects=["accounts", "contacts"])
        self.assertEqual((self.cursor(), self.cursor("Contact")), (before, self.now))
        self.assertIn("waiting for Account", studio.runs(self.db, 1)[0]["sync_mode"])

    def test_bulk_timeout_attempts_abort_before_delete(self):
        client = self.runner().sf_client
        self.addCleanup(client.session.close)
        client.access_token = "sample"
        with (
            patch.object(client, "create_bulk_query_job", return_value="job"),
            patch.object(client, "get_bulk_job_status", return_value={"state": "InProgress"}),
            patch.object(client.session, "request") as request,
            self.assertRaisesRegex(SalesforceAPIError, "timed out"),
        ):
            list(client.iter_bulk_query("SELECT Id FROM Account", timeout=-1))
        self.assertEqual([call.args[0] for call in request.call_args_list], ["PATCH", "DELETE"])
        self.assertEqual(request.call_args_list[0].kwargs["json"], {"state": "Aborted"})

    def test_deleted_and_duplicate_events_keep_data(self):
        self.accounts()
        data = mock.load_data()
        key = data["Account"][0]["Id"]
        self.advance()
        event = dict(id=key, deletedDate=self.now.isoformat())
        data["_deleted"] = {"Account": [event, event]}
        data["Account"].pop(0)
        mock.save_data(data)
        job = self.runner()
        lookup = job.sf_client.changes

        def duplicate(name, kind, start, end):
            response = lookup(name, kind, start, end)
            if kind == "updated":
                response["ids"] = [key, key]
            return response

        with patch.object(job.sf_client, "changes", side_effect=duplicate):
            result = job.run(objects=["accounts"])
        self.assertEqual((result["skipped"], result["deletions"]), (1, 1))
        self.advance()
        self.assertEqual(self.accounts()["deletions"], 0)
        with self.db.engine.connect() as conn:
            self.assertEqual(conn.scalar(select(sf_deletion_events.c.record_id)), key)
            self.assertTrue(conn.scalar(select(sf_accounts.c.id).where(sf_accounts.c.id == key)))

    def test_expired_cursor_recovers_and_flags_gap_without_inferring_deletions(self):
        self.accounts()
        self.advance(16 * 1440)
        data = mock.load_data()
        data["Account"].pop()
        data["_deleted"] = {
            "Account": [
                dict(id="001000000000099AAA", deletedDate=(self.now - timedelta(days=2)).isoformat())
            ]
        }
        mock.save_data(data)
        self.edit([("Account", "Name")])
        result = self.accounts()
        self.assertEqual((result["sync_mode"], result["changed"], result["deletions"]), ("recovery", 1, 1))
        self.assertTrue(result["deletion_gap"])
        self.assertEqual(self.cursor(), self.now)
        self.assertEqual(self.db.get_record_count("sf_accounts"), 2)
        self.advance()
        self.assertTrue(self.accounts()["deletion_gap"])

    def test_competing_worker_and_expired_lease_are_fenced(self):
        other = DatabaseManager(self.db.db_url)
        self.addCleanup(other.engine.dispose)
        self.db.init_schema()
        now = datetime.now(timezone.utc)
        first = self.db.log_sync_run("RUNNING", now, None, claim=True)
        with self.assertRaises(SyncBusy):
            SalesforceETLPipeline(config=self.config, manager=other, mode="full").run()
        with self.db.engine.begin() as conn:
            conn.execute(writer.update().values(heartbeat=now - timedelta(hours=1)))
        self.accounts()
        with self.assertRaises(SyncBusy):
            other.finish_window(first, "mock", "Account", now, False, [])
        with other.engine.connect() as conn:
            self.assertEqual(
                conn.scalar(select(sf_sync_history.c.status).where(sf_sync_history.c.id == first)), "FAILED"
            )
        self.assertEqual(self.cursor(), self.now)

    def test_source_and_object_isolation(self):
        self.accounts()
        self.assertIsNone(self.cursor("Contact"))
        self.advance()
        other = self.runner()
        other.sf_client.source = "other-org"
        with self.assertRaises(SourceMismatch):
            other.run(objects=["accounts"])
        self.assertIsNone(self.db.checkpoint("other-org", "Account"))
        result = self.runner().run(objects=["accounts", "contacts"])
        self.assertEqual(result["sync_mode"], "incremental, initial")
        self.assertEqual(self.cursor("Contact"), self.now)

    def test_missing_record_does_not_advance_or_imply_deletion(self):
        self.accounts()
        before = self.cursor()
        self.advance()
        self.edit([("Account", "Name")])
        for response in ([], [None], [{"Id": "wrong"}]):
            job = self.runner()
            with (
                patch.object(job.sf_client, "retrieve", return_value=response),
                self.assertRaises(SalesforceAPIError),
            ):
                job.run(objects=["accounts"])
            self.assertEqual(self.cursor(), before)
            self.assertEqual(self.db.get_record_count("sf_deletion_events"), 0)

    def test_early_delete_log_purge_uses_bulk_and_preserves_gap(self):
        self.accounts()
        self.advance()
        job = self.runner()
        lookup = job.sf_client.changes

        def short_log(name, kind, start, end):
            data = lookup(name, kind, start, end)
            if kind == "deleted":
                data["earliestDateAvailable"] = (start + timedelta(minutes=3)).isoformat()
            return data

        with patch.object(job.sf_client, "changes", side_effect=short_log):
            result = job.run(objects=["accounts"])
        self.assertEqual(
            (result["sync_mode"], result["deletion_gap"], result["skipped"]), ("recovery", True, 2)
        )

    def test_oauth_identity_must_remain_stable(self):
        client = SalesforceConfig(use_mock=False).client()
        self.addCleanup(client.session.close)
        response = Response()
        response.status_code = 200
        data = {
            "access_token": "sample",
            "instance_url": "https://example.invalid",
            "id": "https://example.invalid/id/00D000000000001AAA/005000000000001AAA",
        }
        with (
            patch.object(client.session, "post", return_value=response),
            patch.object(response, "json", return_value=data),
        ):
            client.authenticate()
            self.assertEqual(client.source, "/id/00D000000000001AAA/005000000000001AAA")
            data["id"] = data["id"].replace("00D000000000001", "00D000000000002")
            with self.assertRaises(SalesforceAPIError):
                client.authenticate()

    def test_live_minute_boundary_and_partial_coverage(self):
        self.accounts()
        start = self.cursor()
        self.advance()
        job = self.runner()
        client = job.sf_client
        client.use_mock = False
        self.now += timedelta(seconds=42)
        with (
            patch.object(client, "authenticate"),
            patch.object(client, "changes", wraps=client.changes) as feeds,
        ):
            job.run(objects=["accounts"])
        self.assertEqual(feeds.call_count, 2)
        self.assertEqual(feeds.call_args.args[2:], (start, self.now.replace(second=0)))
        self.assertEqual(self.cursor(), self.now.replace(second=0))
        with patch.object(client, "authenticate"):
            self.assertEqual(job.run(objects=["accounts"])["api_requests"], 0)

    def test_collection_batches_and_request_body(self):
        job = self.runner()
        client = job.sf_client
        self.addCleanup(client.session.close)
        ids = [f"001{i:012d}AAA" for i in range(2001)]
        fields = ["Id", "CreatedDate", "LastModifiedDate"]

        def page(method, path, json):
            self.assertEqual((method, path), ("POST", "composite/sobjects/Account"))
            self.assertEqual(json["fields"], fields)
            return [
                dict(Id=k, CreatedDate=self.now.isoformat(), LastModifiedDate=self.now.isoformat())
                for k in json["ids"]
            ]

        with patch.object(client, "_replication", side_effect=page) as api:
            rows = list(retrieve(client, "Account", fields, ids, set(), {}, self.now, self.now))
        self.assertEqual([row["Id"] for row in rows], ids)
        self.assertEqual([len(c.kwargs["json"]["ids"]) for c in api.call_args_list], [2000, 1])

    def test_bulk_header_counts_and_missing_locator(self):
        client = self.runner().sf_client
        self.addCleanup(client.session.close)
        client.access_token = "sample"
        response = Response()
        response.status_code = 200
        response.headers.update({"Sforce-Locator": "null", "Sforce-NumberOfRecords": "1"})
        response._content = b"Name\nDemo\n"
        with patch.object(client.session, "get", return_value=response):
            self.assertEqual(list(client.iter_bulk_results("job", 10)), [{"Name": "Demo"}])
            response.headers["Sforce-NumberOfRecords"] = "2"
            with self.assertRaises(SalesforceAPIError):
                list(client.iter_bulk_results("job", 10))
            response.headers["Sforce-NumberOfRecords"] = "1"
            del response.headers["Sforce-Locator"]
            with self.assertRaises(SalesforceAPIError):
                list(client.iter_bulk_results("job", 10))

    def test_short_bulk_does_not_create_checkpoint(self):
        job = self.runner()
        client = job.sf_client
        with (
            patch.object(client, "iter_bulk_results", return_value=iter(())),
            self.assertRaises(SalesforceAPIError),
        ):
            job.run(objects=["accounts"])
        self.assertIsNone(self.cursor())
        self.assertFalse(mock.mock_bulk_jobs)
        self.assertEqual(self.accounts()["changed"], 2)

    def test_id_limit_splits_window_and_respects_earlier_coverage(self):
        self.accounts()
        start = self.cursor()
        self.advance(10)
        job = self.runner()
        lookup = job.sf_client.changes
        seen = []

        def limited(name, kind, a, b):
            if b - a > timedelta(minutes=5):
                raise ReplicationWindowError("EXCEEDED_ID_LIMIT")
            result = lookup(name, kind, a, b)
            if kind == "deleted":
                seen.append(a)
                if b == self.now:
                    result["latestDateCovered"] = (b - timedelta(minutes=1)).isoformat()
            return result

        with patch.object(job.sf_client, "changes", side_effect=limited):
            job.run(objects=["accounts"])
        self.assertEqual(seen, [start, start + timedelta(minutes=5)])
        self.assertEqual(self.cursor(), self.now - timedelta(minutes=1))
