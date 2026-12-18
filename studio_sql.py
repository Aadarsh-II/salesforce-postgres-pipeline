"""A bounded SELECT workbench on the CRM tables."""

import sqlite3
from contextlib import contextmanager
from time import monotonic

from sqlglot import exp, parse
from sqlglot.errors import SqlglotError

from db import metadata

TABLES = frozenset(metadata.tables)
FUNCTIONS = frozenset(
    """
    COUNT SUM AVG MIN MAX ROUND ABS CAST LOWER UPPER LEFT RIGHT SUBSTRING TRIM
    LENGTH COALESCE NULLIF CURRENT_DATE CURRENT_TIMESTAMP CASE IF ROW_NUMBER
    RANK DENSE_RANK DATE DATE_TRUNC TIMESTAMP_TRUNC EXTRACT
""".split()
)


class InvalidQuery(ValueError):
    pass


def select_sql(query, dialect, limit):
    try:
        statements = parse(query, dialect=dialect)
        if len(statements) != 1 or not isinstance(statements[0], (exp.Select, exp.Union)):
            raise InvalidQuery
        tree = statements[0]
        if tree.find(exp.DDL, exp.DML, exp.Command, exp.Into, exp.Lock):
            raise InvalidQuery
        for table in tree.find_all(exp.Table):
            if table.db or table.catalog or table.name.lower() not in TABLES:
                raise InvalidQuery
        for func in tree.find_all(exp.Func):
            if func.sql_name() not in FUNCTIONS:
                raise InvalidQuery
        # Keep ORDER BY and OFFSET on the outermost query.
        requested = tree.args.get("limit")
        if requested is not None:
            if (
                not isinstance(requested, exp.Limit)
                or not requested.expression
                or not requested.expression.is_int
            ):
                raise InvalidQuery
            limit = min(limit, int(requested.expression.this))
        return tree.limit(limit).sql(dialect=dialect, comments=False)
    except (SqlglotError, ValueError) as exc:
        raise InvalidQuery from exc


@contextmanager
def readonly(conn):
    if conn.dialect.name == "postgresql":
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        conn.exec_driver_sql("SET LOCAL statement_timeout = '5s'")
        conn.exec_driver_sql("SET LOCAL ROLE sf_studio_reader")
        conn.exec_driver_sql("SET LOCAL search_path = pg_catalog, public")
        yield
        return

    raw = conn.connection.driver_connection
    deadline = monotonic() + 5

    def authorize(action, table, column, database, source):
        if action == sqlite3.SQLITE_READ and table.lower() in TABLES:
            return sqlite3.SQLITE_OK
        if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION):
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    raw.set_authorizer(authorize)
    raw.set_progress_handler(lambda: monotonic() > deadline, 1000)
    try:
        yield
    finally:
        raw.set_progress_handler(None, 0)
        raw.set_authorizer(None)


def query_rows(manager, query, limit):
    dialect = "sqlite" if manager.is_sqlite else "postgres"
    sql = select_sql(query, dialect, limit)
    with manager.engine.connect() as conn, readonly(conn):
        result = conn.exec_driver_sql(sql, execution_options={"no_parameters": True})
        return list(result.keys()), [list(row) for row in result.fetchmany(limit)]
