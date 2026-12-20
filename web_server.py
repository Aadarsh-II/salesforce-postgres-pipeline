"""Authenticated Pipeline Studio. Connection overrides live in this process only."""

import logging
import os
import secrets
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional

import requests
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import inspect, select
from sqlalchemy.engine import make_url

from db import DatabaseManager, sf_sync_history, sync_costs
from pipeline import OBJECTS, SalesforceETLPipeline
from reconciliation import CheckUnavailable, compare_object
from settings import SalesforceConfig, database_url, sync_mode
from studio_sql import TABLES, InvalidQuery, query_rows

logger = logging.getLogger("StudioServer")
auth = HTTPBasic()


def authorize(request: Request, credentials: HTTPBasicCredentials = Depends(auth)):
    passwords = {
        "admin": os.getenv("STUDIO_ADMIN_PASSWORD"),
        "viewer": os.getenv("STUDIO_VIEWER_PASSWORD"),
    }
    expected = passwords.get(credentials.username)
    if not expected or not secrets.compare_digest(credentials.password.encode(), expected.encode()):
        raise HTTPException(401, "Studio login required", headers={"WWW-Authenticate": "Basic"})
    if (
        request.method == "POST"
        and request.headers.get("content-type", "").split(";")[0] != "application/json"
    ):
        raise HTTPException(415, "Expected JSON")
    return credentials.username


def admin(role=Depends(authorize)):
    if role != "admin":
        raise HTTPException(403, "Administrator access required")


app = FastAPI(title="Pipeline Studio", dependencies=[Depends(authorize)], openapi_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1000)


@app.exception_handler(RequestValidationError)
async def invalid_settings(request, exc):
    # Validation details may include submitted passwords.
    return JSONResponse({"detail": "Invalid request. Check the fields and try again."}, status_code=422)


@dataclass(frozen=True)
class Connections:
    salesforce: SalesforceConfig
    db: DatabaseManager
    connection_id: str = field(default_factory=lambda: uuid.uuid4().hex)


state_lock = threading.RLock()
current = None


def connections():
    global current
    with state_lock:
        if current is None:
            state = Connections(SalesforceConfig.from_env(), DatabaseManager(database_url()))
            try:
                state.db.init_schema()
            except Exception:
                state.db.engine.dispose()
                raise
            current = state
        return current


class DatabaseConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    database_url: Optional[SecretStr] = None
    host: Optional[str] = None
    port: Optional[int] = Field(None, ge=1, le=65535)
    database: Optional[str] = None
    user: Optional[str] = None
    password: Optional[SecretStr] = None


class QueryRequest(BaseModel):
    query: str = Field(min_length=1, max_length=20000)
    limit: int = Field(default=100, ge=1, le=1000)


class JobRunRequest(BaseModel):
    sync_mode: Optional[Literal["full", "incremental"]] = None
    sync_accounts: bool = True
    sync_contacts: bool = True
    sync_opportunities: bool = True
    use_bulk_api: Optional[bool] = None


def db_candidate(cfg, manager):
    if not cfg or not cfg.model_fields_set:
        return manager
    old = manager.db_url
    raw = cfg.database_url.get_secret_value() if cfg.database_url else ""
    if raw:
        url = make_url(raw)
        if url.query.keys() - {"sslmode"}:
            raise ValueError("Configure extra driver options on the server")
    else:
        edits = cfg.model_dump(exclude_none=True, exclude={"database_url", "password", "user"})
        if cfg.user:
            edits["username"] = cfg.user
        if cfg.password:
            edits["password"] = cfg.password.get_secret_value()
        if not edits:
            return manager
        if manager.is_sqlite:
            raise ValueError("Use a full PostgreSQL URL to switch databases")
        url = old.set(**edits)
        if (url.host, url.port, url.username) != (old.host, old.port, old.username) and not cfg.password:
            raise ValueError("Re-enter credentials for a new destination")
    if url.get_backend_name() != "postgresql" or "****" in (url.password or ""):
        raise ValueError("Expected a PostgreSQL URL without masked values")
    return DatabaseManager(url)


def sf_candidate(cfg, previous):
    if not cfg:
        return previous
    updates = cfg.model_dump(exclude_unset=True)
    for key in ("password", "security_token", "client_secret"):
        if not updates.get(key):
            updates.pop(key, None)
    for key in ("login_url", "instance_url"):
        if key in updates and updates[key] != getattr(previous, key):
            raise HTTPException(422, "Set Salesforce endpoints on the server")
    return previous.model_copy(update=updates)


def sql_enabled():
    return os.getenv("STUDIO_SQL_ENABLED", "true").lower() == "true"


def require_sql():
    if not sql_enabled():
        raise HTTPException(403, "SQL Studio is disabled")


def db_summary(manager):
    url = manager.db_url
    return {
        "dialect": manager.engine.dialect.name,
        "is_sqlite": manager.is_sqlite,
        "host": url.host or "",
        "port": url.port or 5432,
        "database": url.database or "",
        "user": url.username or "",
    }


def runs(manager, limit):
    with manager.engine.connect() as conn:
        costs = [col for col in sync_costs.c if col.name != "run_id"]
        rows = conn.execute(
            select(sf_sync_history, *costs)
            .outerjoin(sync_costs, sf_sync_history.c.id == sync_costs.c.run_id)
            .order_by(sf_sync_history.c.id.desc()).limit(limit)
        )
        return [dict(row) for row in rows.mappings()]


@app.get("/api/overview")
def get_overview(role=Depends(authorize)):
    try:
        state = connections()
        counts = {table: state.db.get_record_count(table) for table in TABLES}
        latest = runs(state.db, 1)
    except Exception as exc:
        raise HTTPException(503, "Database unavailable") from exc
    return {
        "status": "healthy",
        "connection_id": state.connection_id,
        "role": role,
        "sql_enabled": sql_enabled(),
        "database": db_summary(state.db),
        "counts": counts,
        "salesforce": state.salesforce.model_dump(
            include={"use_mock", "use_bulk_api", "instance_url", "api_version", "auth_method"}
        ),
        "sync_mode": sync_mode(),
        "last_sync": latest[0] if latest else None,
        "system_time": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/api/connection/status", dependencies=[Depends(admin)])
def get_connection_status():
    state = connections()
    return {
        "salesforce": state.salesforce.model_dump(
            exclude={"password", "security_token", "client_secret"}
        ),
        "database": db_summary(state.db),
    }


@app.post("/api/connection/test-salesforce", dependencies=[Depends(admin)])
def test_salesforce_connection(cfg: Optional[SalesforceConfig] = None):
    start = time.monotonic()
    config = sf_candidate(cfg, connections().salesforce)
    try:
        client = config.client()
        with client.session:
            client.authenticate()
            count = client.account_count()
        return {
            "success": True,
            "latency_ms": round((time.monotonic() - start) * 1000, 2),
            "accounts_found": count,
            "message": f"Connected. {count} accounts available.",
        }
    except Exception as exc:
        return {
            "success": False,
            "message": f"Salesforce test failed ({type(exc).__name__}). Check server settings.",
        }


@app.post("/api/connection/test-db", dependencies=[Depends(admin)])
def test_database_connection(cfg: Optional[DatabaseConfig] = None):
    start = time.monotonic()
    candidate = None
    try:
        old = connections().db
        candidate = db_candidate(cfg, old)
        tables = sorted(TABLES.intersection(inspect(candidate.engine).get_table_names()))
        return {
            "success": True,
            "tables_found": tables,
            "dialect": candidate.engine.dialect.name,
            "latency_ms": round((time.monotonic() - start) * 1000, 2),
            "message": f"Connected to {candidate.engine.dialect.name}.",
        }
    except Exception:
        return {
            "success": False,
            "message": "Database test failed. Verify the destination and credentials.",
        }
    finally:
        if candidate is not None and candidate is not old:
            candidate.engine.dispose()


@app.post("/api/connection/save", dependencies=[Depends(admin)])
def save_connection_settings(
    salesforce: Optional[SalesforceConfig] = None, database: Optional[DatabaseConfig] = None
):
    global current
    with state_lock:
        old = connections()
        config = sf_candidate(salesforce, old.salesforce)
        candidate = None
        try:
            candidate = db_candidate(database, old.db)
            if candidate is not old.db:
                candidate.init_schema()
        except Exception as exc:
            if candidate is not None and candidate is not old.db:
                candidate.engine.dispose()
            raise HTTPException(422, "Database connection failed. No settings changed.") from exc
        current = Connections(config, candidate)
        if candidate is not old.db:
            old.db.engine.dispose()
    return {
        "success": True,
        "message": "Applied to this Studio process. Scheduled runs use server settings.",
    }


comparison_lock = threading.Lock()


@app.post("/api/reconcile/{object_key}", dependencies=[Depends(admin)])
def reconcile_object(object_key: str, request: Request):
    if object_key not in OBJECTS:
        raise HTTPException(404, "Unknown Salesforce object")
    # Only inspect an established connection. connections() may create tables.
    with state_lock:
        state = current
    if state is None:
        raise HTTPException(409, "Refresh Overview to connect to the database first.")
    expected = request.headers.get("X-Studio-Connection")
    if expected is not None and expected != state.connection_id:
        raise HTTPException(409, "Connection settings changed. Refresh Overview and retry.")
    if not comparison_lock.acquire(blocking=False):
        raise HTTPException(409, "Another comparison is running. Try again shortly.")
    try:
        with jobs_lock:
            if any(job["status"] == "RUNNING" for job in active_jobs.values()):
                raise HTTPException(409, "Wait for the Studio sync to finish.")
        try:
            client = state.salesforce.client()
            with client.session:
                result = compare_object(client, state.db, object_key)
        except CheckUnavailable as exc:
            raise HTTPException(409, str(exc)) from exc
        except Exception as exc:
            logger.warning("Comparison failed for %s (%s)", object_key, type(exc).__name__)
            raise HTTPException(502, "Check the Salesforce and database connections, then retry.") from exc
        with state_lock:
            if state is not current:
                raise HTTPException(409, "Connection settings changed. Refresh Overview and retry.")
        name = state.db.db_url.database or ""
        if state.db.is_sqlite:
            name = Path(name).name or "In-memory SQLite"
        return dict(result, use_mock=state.salesforce.use_mock, database=name, connection_id=state.connection_id)
    finally:
        comparison_lock.release()


jobs_lock = threading.Lock()
active_jobs = {}


def _run_pipeline_job(job_id, state, selected, bulk, mode):
    job = active_jobs[job_id]
    start = time.monotonic()

    def progress(step, message, metrics):
        with jobs_lock:
            job.update(step=step, metrics=metrics)
            job["logs"].append(
                {
                    "time": datetime.now(timezone.utc).strftime("%H:%M:%S"),
                    "level": "INFO",
                    "message": message,
                }
            )
            del job["logs"][:-500]

    status, error = "FAILED", None
    try:
        runner = SalesforceETLPipeline(use_bulk_api=bulk, config=state.salesforce, manager=state.db, mode=mode)
        metrics = runner.run(objects=selected, progress=progress)
        progress("5. COMPLETED", "Sync completed", metrics)
        status = "SUCCESS"
    except Exception as exc:
        error = f"{type(exc).__name__} at {job['step']}"
    finally:
        with jobs_lock:
            job.update(
                status=status,
                error_message=error,
                duration_seconds=round(time.monotonic() - start, 2),
                completed_at=datetime.now(timezone.utc).isoformat(),
            )
            if error:
                job["step"] = "FAILED"
                job["logs"].append({"time": job["completed_at"], "level": "ERROR", "message": error})
                del job["logs"][:-500]


@app.post("/api/jobs/run", dependencies=[Depends(admin)])
def run_job(req: JobRunRequest, background_tasks: BackgroundTasks):
    selected = [key for key in OBJECTS if getattr(req, "sync_" + key)]
    if not selected:
        raise HTTPException(422, "Choose at least one object")
    state = connections()
    job_id = f"job-{uuid.uuid4().hex[:12]}"
    with jobs_lock:
        if any(job["status"] == "RUNNING" for job in active_jobs.values()):
            raise HTTPException(409, "Another Studio job is running")
        while len(active_jobs) >= 50:
            active_jobs.pop(next(iter(active_jobs)))
        active_jobs[job_id] = dict(
            job_id=job_id,
            status="RUNNING",
            step="INIT",
            logs=[],
            started_at=datetime.now(timezone.utc).isoformat(),
        )
    background_tasks.add_task(_run_pipeline_job, job_id, state, selected, req.use_bulk_api, req.sync_mode)
    return {"job_id": job_id, "status": "RUNNING"}


@app.get("/api/jobs/status/{job_id}")
def get_job_status(job_id: str):
    with jobs_lock:
        job = active_jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "Job no longer available")
        return dict(job, logs=job["logs"].copy())


@app.get("/api/jobs/history")
def get_job_history(limit: int = 50):
    return {"runs": runs(connections().db, min(max(1, limit), 500))}


@app.get("/api/sql/schema", dependencies=[Depends(require_sql)])
def get_sql_schema():
    manager = connections().db
    inspector = inspect(manager.engine)
    tables = []
    for name in sorted(TABLES.intersection(inspector.get_table_names())):
        columns = [
            dict(
                name=c["name"],
                type=str(c["type"]),
                nullable=c["nullable"],
                primary_key=c["name"] == "id",
            )
            for c in inspector.get_columns(name)
        ]
        tables.append(dict(table_name=name, row_count=manager.get_record_count(name), columns=columns))
    return {"tables": tables}


@app.post("/api/sql/execute", dependencies=[Depends(require_sql)])
def execute_sql(req: QueryRequest):
    start = time.monotonic()
    try:
        columns, rows = query_rows(connections().db, req.query, req.limit)
    except InvalidQuery as exc:
        raise HTTPException(
            403, "Query blocked for safety. Use one supported SELECT on CRM tables."
        ) from exc
    except Exception:
        return {"success": False, "error": "Query failed. Check the SQL and Studio reader role."}
    return {
        "success": True,
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "execution_time_ms": round((time.monotonic() - start) * 1000, 2),
        "query": req.query,
    }


@app.post("/api/mock/{action}", dependencies=[Depends(admin)])
def mock_action(action: str):
    config = connections().salesforce
    if not config.use_mock or action not in ("mutate", "seed"):
        raise HTTPException(404, "Mock actions unavailable")
    try:
        response = requests.post(
            f"{config.instance_url.rstrip('/')}/mock/{action}", timeout=10, allow_redirects=False
        )
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as exc:
        raise HTTPException(502, "Mock service unavailable") from exc


STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def serve_index():
    return FileResponse(STATIC_DIR / "index.html")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=os.getenv("STUDIO_HOST", "127.0.0.1"), port=int(os.getenv("PORT", "8000")))
