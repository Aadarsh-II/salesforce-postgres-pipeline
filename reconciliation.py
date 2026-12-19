"""Compare one visible Salesforce object with its mapped database rows."""

import re
import time
from contextlib import contextmanager
from datetime import datetime, timezone

from sqlalchemy import func, select

from db import normalize, sf_sync_history, utc
from pipeline import OBJECTS

ROW_LIMIT = 10_000
SAMPLE_LIMIT = 3


class CheckUnavailable(Exception):
    """Messages are safe to show to Studio admins."""


@contextmanager
def _reader(db):
    with db.engine.connect() as conn:
        if not db.is_sqlite:
            conn.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
        yield conn


def _run_count(db):
    # Read both in one statement. A CLI or scheduler run can start and
    # finish entirely within a comparison, even in a different process.
    with _reader(db) as conn:
        total, active = conn.execute(
            select(func.count(), func.count().filter(sf_sync_history.c.status == "RUNNING")).select_from(
                sf_sync_history
            )
        ).one()
    if active:
        raise CheckUnavailable("A sync is running or unfinished. Check run history before retrying.")
    return total


def _values(row, columns):
    return {
        col.name: utc(row[col.name])
        if col.name in {"created_date", "last_modified_date"}
        else normalize(col, row[col.name])
        for col in columns
        if col.name != "id"
    }


def _read_source(client, object_key, columns, deadline):
    name, _, transform, fields = OBJECTS[object_key]
    fields += ", CreatedDate, LastModifiedDate"
    rows = {}
    required = {field.strip() for field in fields.split(",")}
    expected = None
    invalid = "Incomplete Salesforce results. Check field access and retry."
    for page in client.query_pages(f"SELECT {fields} FROM {name}"):
        if time.monotonic() > deadline:
            raise CheckUnavailable("The comparison took too long. Retry later.")
        total, done, records = page.get("totalSize"), page.get("done"), page.get("records")
        if (
            type(total) is not int
            or total < 0
            or type(done) is not bool
            or not isinstance(records, list)
        ):
            raise CheckUnavailable(invalid)
        if total > ROW_LIMIT:
            raise CheckUnavailable(
                f"The comparison supports up to {ROW_LIMIT:,} visible Salesforce rows."
            )
        if expected is None:
            expected = total
        if total != expected or len(rows) + len(records) > total:
            raise CheckUnavailable(invalid)
        for row in records:
            if not isinstance(row, dict) or not required.issubset(row):
                raise CheckUnavailable(invalid)
            key = row["Id"]
            if not re.fullmatch(r"[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?", key or "") or key in rows:
                raise CheckUnavailable(invalid)
            mapped = transform(row)
            if not mapped["last_modified_date"] or not mapped["created_date"]:
                raise CheckUnavailable(invalid)
            rows[key] = _values(mapped, columns)

        cursor = page.get("nextRecordsUrl")
        if done:
            if cursor or len(rows) != expected:
                raise CheckUnavailable(invalid)
            return rows
        prefix = f"/services/data/{client.api_version}/query/"
        if (
            not records
            or len(rows) >= total
            or not isinstance(cursor, str)
            or not cursor.startswith(prefix)
        ):
            raise CheckUnavailable(invalid)
    raise CheckUnavailable(invalid)


def compare_object(client, db, object_key):
    """Return counts and bounded evidence only after both reads finish."""
    table = OBJECTS[object_key][1]
    columns = [c for c in table.columns if c.name not in {"raw_data", "synced_at"}]
    started = datetime.now(timezone.utc)
    deadline = time.monotonic() + 60
    runs = _run_count(db)
    source = _read_source(client, object_key, columns, deadline)
    source_count = len(source)
    counts = dict(matched=0, missing=0, not_visible=0, source_newer=0, database_newer=0, different=0)
    samples = {}

    def record(kind, key, fields):
        counts[kind] += 1
        if kind != "matched" and counts[kind] <= SAMPLE_LIMIT:
            samples.setdefault(kind, []).append({"id": key, "fields": fields})

    # Never hold a database transaction open while waiting for Salesforce.
    query = select(*columns).order_by(table.c.id).limit(ROW_LIMIT + 1)
    db_count = 0
    with _reader(db) as conn:
        for db_count, row in enumerate(conn.execute(query).mappings(), 1):
            if db_count > ROW_LIMIT:
                raise CheckUnavailable(f"The comparison supports up to {ROW_LIMIT:,} database rows.")
            key = row["id"]
            values = source.pop(key, None)
            if values is None:
                record("not_visible", key, [])
                continue
            stored = _values(row, columns)
            fields = [name for name in values if values[name] != stored[name]]
            incoming, existing = values["last_modified_date"], stored["last_modified_date"]
            if existing and incoming != existing:
                kind = "source_newer" if incoming > existing else "database_newer"
            else:
                kind = "different" if fields else "matched"
            record(kind, key, fields)

    for key in sorted(source):
        record("missing", key, [])
    if _run_count(db) != runs:
        raise CheckUnavailable("A sync overlapped this comparison. Retry after it finishes.")
    if time.monotonic() > deadline:
        raise CheckUnavailable("The comparison took too long. Retry later.")

    return {
        "object": object_key,
        "started_at": started.isoformat(),
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "source_rows": source_count,
        "database_rows": db_count,
        "counts": counts,
        "samples": samples,
    }
