"""
Salesforce to PostgreSQL Pipeline Studio - Web Server Backend
Provides REST APIs for:
1. System overview & health metrics
2. Connection testing (Salesforce REST/Mock API & PostgreSQL/SQLite)
3. On-demand ETL job execution with real-time log streaming
4. Interactive SQL query execution and schema inspection
5. Mock CRM data mutation and seeding for testing
"""

import json
import logging
import os
import re
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv, set_key
from fastapi import FastAPI, HTTPException, Request, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import inspect, text

from db import DatabaseManager
from pipeline import SalesforceETLPipeline
from salesforce_client import SalesforceClient
from seed_data import seed_mock_file

load_dotenv()

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("StudioServer")

app = FastAPI(
    title="Salesforce to PostgreSQL Pipeline Studio",
    description="Databricks-inspired workspace for Salesforce ETL pipeline management and SQL querying",
    version="2.0.0"
)

# Gzip compression middleware (compresses responses > 1KB)
app.add_middleware(GZipMiddleware, minimum_size=1000)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Shared Database Manager instance
def get_db_url() -> str:
    return os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/salesforce_crm")

db_manager = DatabaseManager(get_db_url())

# In-memory tracking for background jobs
active_jobs: Dict[str, Dict[str, Any]] = {}
job_logs: Dict[str, List[Dict[str, Any]]] = {}

class JobLogHandler(logging.Handler):
    """Custom logging handler to route pipeline logs into a specific job buffer."""
    def __init__(self, job_id: str):
        super().__init__()
        self.job_id = job_id

    def emit(self, record):
        try:
            msg = self.format(record)
            if self.job_id in job_logs:
                job_logs[self.job_id].append({
                    "time": datetime.now(timezone.utc).strftime("%H:%M:%S"),
                    "level": record.levelname,
                    "message": msg
                })
        except Exception:
            pass

# ----------------------------------------------------------------------
# Request / Response Models
# ----------------------------------------------------------------------
class SalesforceConfig(BaseModel):
    use_mock: bool = True
    use_bulk_api: bool = False
    instance_url: str = "http://127.0.0.1:8001"
    login_url: str = "https://login.salesforce.com"
    auth_method: str = "password"
    client_id: Optional[str] = None
    client_secret: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    security_token: Optional[str] = None
    api_version: str = "v59.0"

class DatabaseConfig(BaseModel):
    database_url: Optional[str] = None
    host: Optional[str] = "localhost"
    port: Optional[int] = 5432
    database: Optional[str] = "salesforce_crm"
    user: Optional[str] = "postgres"
    password: Optional[str] = None

class QueryRequest(BaseModel):
    query: str
    limit: int = Field(default=100, ge=1, le=1000)

class JobRunRequest(BaseModel):
    sync_accounts: bool = True
    sync_contacts: bool = True
    sync_opportunities: bool = True
    use_bulk_api: bool = False

# ----------------------------------------------------------------------
# Helper Functions
# ----------------------------------------------------------------------
def sanitize_url(url: str) -> str:
    if "@" in url:
        prefix = url.split("@")[0]
        suffix = url.split("@")[1]
        if ":" in prefix:
            proto_user = prefix.split(":")[:-1]
            return f"{':'.join(proto_user)}:****@{suffix}"
    return url

# ----------------------------------------------------------------------
# API Endpoints
# ----------------------------------------------------------------------

@app.get("/api/overview")
def get_overview():
    """Returns database summary statistics and pipeline sync status."""
    global db_manager
    try:
        db_manager.init_schema()
    except Exception as e:
        logger.warning(f"Could not auto-initialize schema on overview check: {e}")

    tables = ["sf_accounts", "sf_contacts", "sf_opportunities", "sf_field_history", "sf_sync_history"]
    counts = {}
    for tbl in tables:
        try:
            counts[tbl] = db_manager.get_record_count(tbl)
        except Exception:
            counts[tbl] = 0

    # Get last sync run
    last_sync = None
    try:
        with db_manager.engine.connect() as conn:
            stmt = text("SELECT id, status, started_at, completed_at, duration_seconds, accounts_synced, contacts_synced, opportunities_synced, history_changes_logged, error_message FROM sf_sync_history ORDER BY id DESC LIMIT 1")
            row = conn.execute(stmt).mappings().first()
            if row:
                last_sync = dict(row)
                if last_sync.get("started_at"):
                    last_sync["started_at"] = str(last_sync["started_at"])
                if last_sync.get("completed_at"):
                    last_sync["completed_at"] = str(last_sync["completed_at"])
    except Exception as e:
        logger.debug(f"Could not fetch last sync: {e}")

    use_mock = os.getenv("USE_MOCK_SALESFORCE", "true").lower() in ("true", "1", "yes")

    return {
        "status": "healthy",
        "database": {
            "dialect": db_manager.engine.dialect.name,
            "is_sqlite": db_manager.is_sqlite,
            "url": sanitize_url(db_manager.db_url),
        },
        "salesforce": {
            "use_mock": use_mock,
            "use_bulk_api": os.getenv("USE_BULK_API", "false").lower() in ("true", "1", "yes"),
            "instance_url": os.getenv("SALESFORCE_INSTANCE_URL", "http://127.0.0.1:8001"),
            "api_version": os.getenv("SALESFORCE_API_VERSION", "v59.0"),
            "auth_method": os.getenv("AUTH_METHOD", "password"),
        },
        "counts": counts,
        "last_sync": last_sync,
        "system_time": datetime.now(timezone.utc).isoformat()
    }

@app.get("/api/connection/status")
def get_connection_status():
    """Returns current connection configuration with sensitive fields masked."""
    use_mock = os.getenv("USE_MOCK_SALESFORCE", "true").lower() in ("true", "1", "yes")
    return {
        "salesforce": {
            "use_mock": use_mock,
            "use_bulk_api": os.getenv("USE_BULK_API", "false").lower() in ("true", "1", "yes"),
            "instance_url": os.getenv("SALESFORCE_INSTANCE_URL", "http://127.0.0.1:8001"),
            "login_url": os.getenv("SALESFORCE_LOGIN_URL", "https://login.salesforce.com"),
            "auth_method": os.getenv("AUTH_METHOD", "password"),
            "username": os.getenv("SALESFORCE_USERNAME", ""),
            "client_id": os.getenv("SALESFORCE_CLIENT_ID", ""),
            "api_version": os.getenv("SALESFORCE_API_VERSION", "v59.0"),
            "has_client_secret": bool(os.getenv("SALESFORCE_CLIENT_SECRET")),
            "has_password": bool(os.getenv("SALESFORCE_PASSWORD")),
            "has_security_token": bool(os.getenv("SALESFORCE_SECURITY_TOKEN")),
        },
        "database": {
            "dialect": db_manager.engine.dialect.name,
            "is_sqlite": db_manager.is_sqlite,
            "database_url": sanitize_url(db_manager.db_url),
            "host": os.getenv("POSTGRES_HOST", "localhost"),
            "port": int(os.getenv("POSTGRES_PORT", "5432")),
            "database": os.getenv("POSTGRES_DB", "salesforce_crm"),
            "user": os.getenv("POSTGRES_USER", "postgres"),
        }
    }

@app.post("/api/connection/test-salesforce")
def test_salesforce_connection(cfg: Optional[SalesforceConfig] = None):
    """Tests authentication and queries sample metadata from Salesforce or Mock API."""
    start_time = time.time()
    use_mock = cfg.use_mock if cfg else (os.getenv("USE_MOCK_SALESFORCE", "true").lower() in ("true", "1", "yes"))
    instance_url = cfg.instance_url if cfg and cfg.instance_url else os.getenv("SALESFORCE_INSTANCE_URL", "http://127.0.0.1:8001")
    login_url = cfg.login_url if cfg and cfg.login_url else os.getenv("SALESFORCE_LOGIN_URL", "https://login.salesforce.com")
    client_id = (cfg.client_id if cfg and cfg.client_id else os.getenv("SALESFORCE_CLIENT_ID")) or None
    client_secret = (cfg.client_secret if cfg and cfg.client_secret else os.getenv("SALESFORCE_CLIENT_SECRET")) or None
    username = (cfg.username if cfg and cfg.username else os.getenv("SALESFORCE_USERNAME")) or None
    password = (cfg.password if cfg and cfg.password else os.getenv("SALESFORCE_PASSWORD")) or None
    security_token = (cfg.security_token if cfg and cfg.security_token else os.getenv("SALESFORCE_SECURITY_TOKEN")) or None
    auth_method = cfg.auth_method if cfg and cfg.auth_method else os.getenv("AUTH_METHOD", "password")
    api_version = cfg.api_version if cfg and cfg.api_version else os.getenv("SALESFORCE_API_VERSION", "v59.0")

    try:
        client = SalesforceClient(
            instance_url=instance_url,
            login_url=login_url,
            client_id=client_id,
            client_secret=client_secret,
            username=username,
            password=password,
            security_token=security_token,
            auth_method=auth_method,
            api_version=api_version,
            use_mock=use_mock
        )
        token = client.authenticate()
        duration_ms = round((time.time() - start_time) * 1000, 2)

        # Quick query test
        query_result = client.query_all("SELECT count() FROM Account")
        record_count = len(query_result)

        return {
            "success": True,
            "latency_ms": duration_ms,
            "use_mock": use_mock,
            "instance_url": client.instance_url,
            "accounts_found": record_count,
            "token_preview": token[:18] + "..." if token else "none",
            "message": f"Successfully authenticated and queried Salesforce API ({record_count} accounts available)."
        }
    except Exception as e:
        duration_ms = round((time.time() - start_time) * 1000, 2)
        return {
            "success": False,
            "latency_ms": duration_ms,
            "error": str(e),
            "message": f"Salesforce connection test failed: {e}"
        }

@app.post("/api/connection/test-db")
def test_database_connection(cfg: Optional[DatabaseConfig] = None):
    """Tests database ping (SELECT 1) and inspects tables."""
    start_time = time.time()
    db_url = None

    if cfg and cfg.database_url:
        db_url = cfg.database_url
    elif cfg and cfg.host and cfg.user and cfg.database:
        pwd = f":{cfg.password}" if cfg.password else ""
        db_url = f"postgresql://{cfg.user}{pwd}@{cfg.host}:{cfg.port}/{cfg.database}"
    else:
        db_url = get_db_url()

    try:
        test_mgr = DatabaseManager(db_url)
        with test_mgr.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        
        inspector = inspect(test_mgr.engine)
        tables = inspector.get_table_names()
        duration_ms = round((time.time() - start_time) * 1000, 2)

        return {
            "success": True,
            "latency_ms": duration_ms,
            "dialect": test_mgr.engine.dialect.name,
            "is_sqlite": test_mgr.is_sqlite,
            "url": sanitize_url(test_mgr.db_url),
            "tables_found": tables,
            "message": f"Database connected successfully ({test_mgr.engine.dialect.name.upper()})! Found {len(tables)} tables."
        }
    except Exception as e:
        duration_ms = round((time.time() - start_time) * 1000, 2)
        return {
            "success": False,
            "latency_ms": duration_ms,
            "error": str(e),
            "message": f"Database connection failed: {e}"
        }

@app.post("/api/connection/save")
def save_connection_settings(
    salesforce: Optional[SalesforceConfig] = None,
    database: Optional[DatabaseConfig] = None
):
    """Saves updated settings to environment and in-memory manager."""
    global db_manager

    if salesforce:
        os.environ["USE_MOCK_SALESFORCE"] = "true" if salesforce.use_mock else "false"
        os.environ["USE_BULK_API"] = "true" if salesforce.use_bulk_api else "false"
        os.environ["SALESFORCE_INSTANCE_URL"] = salesforce.instance_url
        os.environ["SALESFORCE_LOGIN_URL"] = salesforce.login_url
        os.environ["AUTH_METHOD"] = salesforce.auth_method
        os.environ["SALESFORCE_API_VERSION"] = salesforce.api_version
        if salesforce.client_id:
            os.environ["SALESFORCE_CLIENT_ID"] = salesforce.client_id
        if salesforce.client_secret:
            os.environ["SALESFORCE_CLIENT_SECRET"] = salesforce.client_secret
        if salesforce.username:
            os.environ["SALESFORCE_USERNAME"] = salesforce.username
        if salesforce.password:
            os.environ["SALESFORCE_PASSWORD"] = salesforce.password
        if salesforce.security_token:
            os.environ["SALESFORCE_SECURITY_TOKEN"] = salesforce.security_token

    if database:
        if database.database_url:
            os.environ["DATABASE_URL"] = database.database_url
            db_manager = DatabaseManager(database.database_url)
        elif database.host and database.user and database.database:
            pwd = f":{database.password}" if database.password else ""
            db_url = f"postgresql://{database.user}{pwd}@{database.host}:{database.port}/{database.database}"
            os.environ["DATABASE_URL"] = db_url
            db_manager = DatabaseManager(db_url)

    return {"success": True, "message": "Connection settings applied successfully."}

# ----------------------------------------------------------------------
# Job Runner & Live Log Streaming
# ----------------------------------------------------------------------

def _run_pipeline_job(job_id: str, req: JobRunRequest):
    """Executes the pipeline in a background thread and streams progress logs."""
    job = active_jobs[job_id]
    handler = JobLogHandler(job_id)
    formatter = logging.Formatter("%(message)s")
    handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.addHandler(handler)

    start_time = time.time()
    pipeline = SalesforceETLPipeline(use_bulk_api=req.use_bulk_api)

    def log(msg, level="INFO"):
        job_logs[job_id].append({
            "time": datetime.now(timezone.utc).strftime("%H:%M:%S"),
            "level": level,
            "message": msg
        })

    try:
        engine_label = "Bulk API 2.0 (High Volume)" if req.use_bulk_api else "Standard REST Query API"
        log(f"⚡ Initiating ETL Sync Job #{job_id} [{engine_label}]...", "INFO")
        job["step"] = "1. SCHEMA INIT"
        log("Step 1/5: Initializing Database Schema...", "INFO")
        pipeline.db_manager.init_schema()
        log("Database schema verified (tables and history audit ready).", "SUCCESS")

        job["step"] = "2. AUTHENTICATION"
        log("Step 2/5: Authenticating with Salesforce REST API...", "INFO")
        pipeline.sf_client.authenticate()
        log(f"Authentication verified for {pipeline.sf_client.instance_url}.", "SUCCESS")

        acc_count = acc_diffs = 0
        con_count = con_diffs = 0
        opp_count = opp_diffs = 0

        job["step"] = "3. EXTRACTION & LOAD"
        if req.sync_accounts:
            log("Syncing Accounts...", "INFO")
            acc_count, acc_diffs = pipeline.sync_accounts()
            log(f"Accounts synced: {acc_count} upserted, {acc_diffs} diffs logged.", "SUCCESS")

        if req.sync_contacts:
            log("Syncing Contacts...", "INFO")
            con_count, con_diffs = pipeline.sync_contacts()
            log(f"Contacts synced: {con_count} upserted, {con_diffs} diffs logged.", "SUCCESS")

        if req.sync_opportunities:
            log("Syncing Opportunities...", "INFO")
            opp_count, opp_diffs = pipeline.sync_opportunities()
            log(f"Opportunities synced: {opp_count} upserted, {opp_diffs} diffs logged.", "SUCCESS")

        total_diffs = acc_diffs + con_diffs + opp_diffs
        duration = round(time.time() - start_time, 2)

        job["step"] = "4. AUDIT & LOGGING"
        log("Step 4/5: Recording execution details to sf_sync_history...", "INFO")
        pipeline.db_manager.log_sync_run(
            status="SUCCESS",
            started_at=datetime.fromtimestamp(start_time, tz=timezone.utc),
            completed_at=datetime.now(timezone.utc),
            accounts_synced=acc_count,
            contacts_synced=con_count,
            opportunities_synced=opp_count,
            history_changes_logged=total_diffs
        )

        job["step"] = "5. COMPLETED"
        log(f"ETL Job #{job_id} completed successfully in {duration}s!", "SUCCESS")
        log(f"Summary: Accounts: {acc_count} | Contacts: {con_count} | Opportunities: {opp_count} | Field Diffs: {total_diffs}", "INFO")

        job["status"] = "SUCCESS"
        job["completed_at"] = datetime.now(timezone.utc).isoformat()
        job["duration_seconds"] = duration
        job["metrics"] = {
            "accounts_synced": acc_count,
            "contacts_synced": con_count,
            "opportunities_synced": opp_count,
            "history_changes_logged": total_diffs,
            "duration_seconds": duration
        }

    except Exception as e:
        duration = round(time.time() - start_time, 2)
        log(f"ETL Job #{job_id} failed: {e}", "ERROR")
        job["status"] = "FAILED"
        job["step"] = "FAILED"
        job["completed_at"] = datetime.now(timezone.utc).isoformat()
        job["duration_seconds"] = duration
        job["error_message"] = str(e)

        try:
            pipeline.db_manager.log_sync_run(
                status="FAILED",
                started_at=datetime.fromtimestamp(start_time, tz=timezone.utc),
                completed_at=datetime.now(timezone.utc),
                error_message=str(e)
            )
        except Exception:
            pass
    finally:
        root_logger.removeHandler(handler)

@app.post("/api/jobs/run")
def run_job(req: JobRunRequest, background_tasks: BackgroundTasks):
    """Triggers an integration pipeline run in the background."""
    job_id = f"job-{int(time.time())}-{uuid.uuid4().hex[:6]}"
    active_jobs[job_id] = {
        "job_id": job_id,
        "status": "RUNNING",
        "step": "INIT",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "completed_at": None,
        "duration_seconds": 0.0,
        "metrics": None,
        "error_message": None
    }
    job_logs[job_id] = []

    background_tasks.add_task(_run_pipeline_job, job_id, req)
    return {
        "job_id": job_id,
        "status": "RUNNING",
        "message": f"Job {job_id} started."
    }

@app.get("/api/jobs/status/{job_id}")
def get_job_status(job_id: str):
    """Fetches status and log entries for a given job ID."""
    if job_id not in active_jobs:
        raise HTTPException(status_code=404, detail="Job not found")
    job = active_jobs[job_id]
    return {
        **job,
        "logs": job_logs.get(job_id, [])
    }

@app.get("/api/jobs/history")
def get_job_history(limit: int = 50):
    """Fetches past sync run executions from sf_sync_history."""
    try:
        with db_manager.engine.connect() as conn:
            stmt = text(f"SELECT id, status, started_at, completed_at, duration_seconds, accounts_synced, contacts_synced, opportunities_synced, history_changes_logged, error_message FROM sf_sync_history ORDER BY id DESC LIMIT {limit}")
            rows = conn.execute(stmt).mappings().all()
            result = []
            for r in rows:
                item = dict(r)
                if item.get("started_at"):
                    item["started_at"] = str(item["started_at"])
                if item.get("completed_at"):
                    item["completed_at"] = str(item["completed_at"])
                result.append(item)
            return {"runs": result}
    except Exception as e:
        return {"runs": [], "error": str(e)}

# ----------------------------------------------------------------------
# SQL Studio & Schema Explorer
# ----------------------------------------------------------------------

@app.get("/api/sql/schema")
def get_sql_schema():
    """Inspects database tables and columns for the SQL Schema Browser."""
    try:
        inspector = inspect(db_manager.engine)
        table_names = inspector.get_table_names()
        schema_info = []

        for tbl in table_names:
            columns = []
            for col in inspector.get_columns(tbl):
                columns.append({
                    "name": col["name"],
                    "type": str(col["type"]),
                    "nullable": col.get("nullable", True),
                    "primary_key": col.get("primary_key", False)
                })
            
            # Row count
            row_count = 0
            try:
                row_count = db_manager.get_record_count(tbl)
            except Exception:
                pass

            schema_info.append({
                "table_name": tbl,
                "row_count": row_count,
                "columns": columns
            })

        return {"tables": schema_info}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to inspect database schema: {e}")

@app.post("/api/sql/execute")
def execute_sql(req: QueryRequest):
    """Executes a SQL query safely and returns structured columns and row arrays."""
    clean_query = req.query.strip()
    if not clean_query:
        raise HTTPException(status_code=400, detail="Query cannot be empty")

    # Basic safety filter: block drop database or truncate
    lower_query = clean_query.lower()
    dangerous_keywords = ["drop database", "drop schema", "drop table", "truncate table"]
    for kw in dangerous_keywords:
        if kw in lower_query:
            raise HTTPException(status_code=403, detail=f"Operation '{kw}' is blocked for safety in SQL Studio.")

    # Auto-apply limit if it's a SELECT without LIMIT
    if lower_query.startswith("select") and "limit" not in lower_query:
        clean_query = f"{clean_query} LIMIT {req.limit}"

    start_time = time.time()
    try:
        with db_manager.engine.connect() as conn:
            result = conn.execute(text(clean_query))
            execution_time_ms = round((time.time() - start_time) * 1000, 2)

            if result.returns_rows:
                columns = list(result.keys())
                raw_rows = result.fetchmany(req.limit)
                
                # Format rows to JSON serializable objects
                rows = []
                for row in raw_rows:
                    formatted_row = []
                    for val in row:
                        if isinstance(val, datetime):
                            formatted_row.append(val.isoformat())
                        elif val is None:
                            formatted_row.append(None)
                        elif isinstance(val, (int, float, str, bool)):
                            formatted_row.append(val)
                        else:
                            formatted_row.append(str(val))
                    rows.append(formatted_row)

                return {
                    "success": True,
                    "columns": columns,
                    "rows": rows,
                    "row_count": len(rows),
                    "execution_time_ms": execution_time_ms,
                    "query": clean_query
                }
            else:
                conn.commit()
                return {
                    "success": True,
                    "columns": [],
                    "rows": [],
                    "row_count": result.rowcount,
                    "execution_time_ms": execution_time_ms,
                    "message": f"Statement executed successfully. Affected rows: {result.rowcount}",
                    "query": clean_query
                }
    except Exception as e:
        execution_time_ms = round((time.time() - start_time) * 1000, 2)
        return {
            "success": False,
            "error": str(e),
            "execution_time_ms": execution_time_ms,
            "query": clean_query
        }

# ----------------------------------------------------------------------
# Mock Playground API (Delta Testing)
# ----------------------------------------------------------------------

@app.post("/api/mock/mutate")
def mutate_mock_record():
    """
    Modifies a record in salesforce_mock_data.json so the user can immediately
    trigger a sync and observe the field diff captured in sf_field_history.
    """
    data_file = os.path.join(os.path.dirname(__file__), "salesforce_mock_data.json")
    if not os.path.exists(data_file):
        raise HTTPException(status_code=404, detail="salesforce_mock_data.json not found")

    try:
        with open(data_file, "r") as f:
            data = json.load(f)

        accounts = data.get("Account", [])
        if not accounts:
            raise HTTPException(status_code=400, detail="No Accounts in mock dataset to mutate")

        # Mutate first account
        target = accounts[0]
        old_revenue = target.get("AnnualRevenue", 10000000)
        new_revenue = round(float(old_revenue) * 1.15 + 500000, 2)
        target["AnnualRevenue"] = new_revenue
        target["LastModifiedDate"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000+0000")

        with open(data_file, "w") as f:
            json.dump(data, f, indent=2)

        return {
            "success": True,
            "record_id": target.get("Id"),
            "record_name": target.get("Name"),
            "field": "AnnualRevenue",
            "old_value": old_revenue,
            "new_value": new_revenue,
            "message": f"Mutated Account '{target.get('Name')}' AnnualRevenue from ${old_revenue:,.2f} to ${new_revenue:,.2f}. Run the integration job to see the change captured in sf_field_history!"
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to mutate mock record: {e}")

@app.post("/api/mock/seed")
def reseed_mock_dataset():
    """Reseeds salesforce_mock_data.json with fresh CRM records."""
    try:
        data = seed_mock_file()
        return {
            "success": True,
            "accounts_count": len(data.get("Account", [])),
            "contacts_count": len(data.get("Contact", [])),
            "opportunities_count": len(data.get("Opportunity", [])),
            "message": "Successfully regenerated fresh mock CRM records in salesforce_mock_data.json"
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to reseed mock data: {e}")

# ----------------------------------------------------------------------
# Serve Static Frontend
# ----------------------------------------------------------------------
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
os.makedirs(STATIC_DIR, exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

@app.get("/", response_class=HTMLResponse)
def serve_index():
    index_path = os.path.join(STATIC_DIR, "index.html")
    if os.path.exists(index_path):
        with open(index_path, "r") as f:
            return f.read()
    return "<h1>Pipeline Studio</h1><p>Static files not found. Please create static/index.html.</p>"

if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", "8000"))
    print(f"\n=======================================================")
    print(f"🚀 Salesforce-PostgreSQL Pipeline Studio Starting...")
    print(f"🔗 UI Studio URL: http://localhost:{port}")
    print(f"📖 Swagger API Docs: http://localhost:{port}/docs")
    print(f"=======================================================\n")
    uvicorn.run("web_server:app", host="0.0.0.0", port=port, reload=True)
