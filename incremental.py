"""Salesforce replication windows. Network reads never hold a database transaction."""

import re
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone

from db import utc
from salesforce_client import ReplicationWindowError, SalesforceAPIError

MINUTE = timedelta(minutes=1)


def clock():
    return datetime.now(timezone.utc)


def timestamp(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise SalesforceAPIError("Missing timezone in replication response")
    return utc(stamp)


def record_id(value):
    if not re.fullmatch(r"[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?", value or ""):
        raise SalesforceAPIError("Invalid Salesforce ID")
    return value


def checked(row, fields):
    if not isinstance(row, dict) or not set(fields).issubset(row):
        raise SalesforceAPIError("Incomplete Salesforce record")
    record_id(row["Id"])
    timestamp(row["CreatedDate"])
    timestamp(row["LastModifiedDate"])
    return row


def retrieve(client, name, fields, ids, deleted, costs, end, target):
    missing = set()
    # Collections returns one position per ID, including null for inaccessible rows.
    for i in range(0, len(ids), 2000):
        batch = ids[i : i + 2000]
        rows = client.retrieve(name, fields, batch)
        if not isinstance(rows, list) or len(rows) != len(batch):
            raise SalesforceAPIError("Incomplete Salesforce collection")
        for key, row in zip(batch, rows, strict=True):
            # A later slice can already have deleted a record from this slice.
            # Look ahead only on a null. Its own window must still commit the event.
            while row is None and key not in deleted and end < target:
                _, _, _, later, end = window(client, name, end, target)
                deleted.update(k for k, _ in later)
            if row is None:
                if key in deleted:
                    costs["skipped"] += 1
                else:
                    missing.add(key)
                continue
            if checked(row, fields)["Id"] != key:
                raise SalesforceAPIError("Salesforce collection ID mismatch")
            yield row

    if missing:
        # Rows can disappear between discovery and download. Give the current
        # minute time to close once. Only the next window may log these events.
        missing_before_check = len(missing)
        now = clock()
        until = now
        if not client.use_mock:
            until = now.replace(second=0, microsecond=0) + MINUTE
            time.sleep((until - now).total_seconds())
        while missing and target < until:
            _, _, _, later, target = window(client, name, target, until)
            missing.difference_update(k for k, _ in later)
        if missing:
            raise SalesforceAPIError("Missing Salesforce rows without confirmed deletions")
        costs["skipped"] += missing_before_check


def window(client, name, start, end):
    while True:
        try:
            changes = client.changes(name, "updated", start, end)
            removals = client.changes(name, "deleted", start, end)
            break
        except ReplicationWindowError as exc:
            if str(exc) != "EXCEEDED_ID_LIMIT" or end - start < 2 * MINUTE:
                raise
            end = start + ((end - start) // MINUTE // 2) * MINUTE

    coverage = timestamp(changes["latestDateCovered"]), timestamp(removals["latestDateCovered"])
    earliest = timestamp(removals["earliestDateAvailable"])
    if max(coverage) > end or earliest > end:
        raise SalesforceAPIError("Invalid Salesforce coverage")
    covered = min(coverage)
    if not client.use_mock:
        covered = covered.replace(second=0, microsecond=0)
    if not isinstance(changes["ids"], list) or not isinstance(removals["deletedRecords"], list):
        raise SalesforceAPIError("Incomplete Salesforce change list")
    ids = list(dict.fromkeys(record_id(k) for k in changes["ids"]))
    deleted = list(
        dict.fromkeys(
            (record_id(row["id"]), timestamp(row["deletedDate"])) for row in removals["deletedRecords"]
        )
    )
    return covered, earliest, ids, deleted, end


def replicate(db, client, run_id, name, table, fields, load, costs, report):
    previous = db.checkpoint(client.source, name)
    # Existing rows may come from a full sync or a partially committed bootstrap.
    # Salesforce cannot prove complete deletion history for those rows.
    gap = previous.deletion_gap if previous else db.has_records(table)
    costs["deletion_gap"] |= gap
    # Live replication endpoints ignore seconds. The simulator supports sub-minute runs.
    target = clock()
    if not client.use_mock:
        target = target.replace(second=0, microsecond=0)
    start = utc(previous.covered_until) if previous else target - MINUTE
    if start > target:
        raise SalesforceAPIError("Checkpoint ahead of local clock")
    if start == target:
        report("incremental")
        return

    while start < target:
        # Keep collecting available deletions after a long outage. Leave a margin
        # at the rolling 15-day boundary for network latency and minute rounding.
        if target - start >= timedelta(days=15):
            start = target - timedelta(days=15) + 2 * MINUTE
            gap = True
            baseline = True
        else:
            baseline = not previous
        try:
            covered, earliest, ids, deleted, end = window(client, name, start, target)
        except ReplicationWindowError as exc:
            if str(exc) != "INVALID_REPLICATION_DATE" or not previous:
                raise
            # Recover current values, never infer deletions from a missing ID.
            covered, earliest, ids, deleted, end = window(client, name, target - MINUTE, target)
            available = max(start, earliest.replace(second=0, microsecond=0) + MINUTE)
            if available < target - MINUTE:
                covered, earliest, ids, deleted, end = window(client, name, available, target)
            baseline = gap = True
        if earliest > start and previous:
            baseline = gap = True
        costs["deletion_gap"] |= gap
        if previous and covered <= start:
            report(f"waiting for {name}")
            return

        if baseline:
            # Establish the safe replay boundary BEFORE starting the Bulk snapshot.
            report("recovery" if previous else "initial")
            query = f"SELECT {', '.join(fields)} FROM {name}"
            with closing(client.iter_bulk_query(query, page_size=10000)) as rows:
                load(checked(row, fields) for row in rows)
        else:
            report("incremental")
            load(retrieve(client, name, fields, ids, {k for k, _ in deleted}, costs, end, target))

        costs["deletions"] += db.finish_window(run_id, client.source, name, covered, gap, deleted)
        if baseline or covered < end:
            break
        start = covered
