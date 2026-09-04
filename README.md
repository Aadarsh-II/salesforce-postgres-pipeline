# Salesforce CRM to PostgreSQL Data Pipeline (v2.0)

A production-ready, modular Python ETL pipeline designed to extract CRM business data (Accounts, Contacts, Opportunities) from Salesforce via RESTful APIs and store them idempotently in a local PostgreSQL database.

Documents, files, and binary attachments are strictly excluded to keep the pipeline fast, lightweight, and focused purely on structured relational CRM data.

---

## What's New in v2.0

- ⚡ **Pipeline Studio Web UI (`run_ui.sh` / `web_server.py`)**: Databricks-inspired modern dark web workspace to manage connections, trigger integration runs with real-time logs, and explore CRM data using an interactive SQL query workbench.
- 📦 **Salesforce Bulk API 2.0 Support**: Asynchronous query processing streaming RFC 4180 CSV records for high-volume enterprise datasets, avoiding REST pagination timeouts and saving API quota.
- 📜 **Change History & Audit Trail (`sf_field_history`)**: Automatically detects field-level diffs on each sync run and logs old vs. new values with timestamps.
- ⏱️ **Pipeline Execution History (`sf_sync_history`)**: Records each pipeline execution's duration, status, records synced, and history changes.
- 🔐 **OAuth 2.0 JWT Bearer Token Flow (RFC 7523)**: Enterprise-grade certificate-based authentication for headless server-to-server integration without password expiration issues.
- 🔔 **Webhook Alerting (`webhook.py`)**: Real-time notifications for Slack, Discord, and custom webhooks reporting sync status and metrics.
- ⏰ **Configurable Sync Scheduler (`scheduler.py`)**: Runs recurring syncs on an interval (e.g. every 15 minutes) with graceful shutdown handling.

---

## System Architecture

```
 ┌────────────────────────────────────────────────────────┐
 │ Salesforce CRM (Real Org or Local Mock REST Server)    │
 │   - Standard SObjects: Account, Contact, Opportunity   │
 │   - OAuth 2.0 Auth: Username/Password OR JWT Bearer    │
 │   - REST Query API: /services/data/v59.0/query         │
 └──────────────────────────┬─────────────────────────────┘
                            │ REST API (JSON)
                            ▼
 ┌────────────────────────────────────────────────────────┐
 │ Python ETL & Transformation Engine                     │
 │   - salesforce_client.py (OAuth2, SOQL query, paging)  │
 │   - pipeline.py (Batching, field mapping, cleaning)    │
 │   - scheduler.py (Configurable periodic sync interval) │
 │   - webhook.py (Slack / Discord / HTTP alerts)         │
 └──────────────────────────┬─────────────────────────────┘
                            │ SQL Upsert + History Diffs
                            ▼
 ┌────────────────────────────────────────────────────────┐
 │ Local Relational Database (PostgreSQL / SQLite)        │
 │   - sf_accounts, sf_contacts, sf_opportunities         │
 │   - sf_field_history (field-by-field audit trail)      │
 │   - sf_sync_history (execution run metrics)            │
 │   - Persistent Docker Volume (postgres_data)           │
 └────────────────────────────────────────────────────────┘
```

---

## Directory Structure

```
salesforce-postgres-pipeline/
├── Dockerfile                  # Container definition for pipeline and mock services
├── docker-compose.yml          # Multi-container stack (PostgreSQL + Mock API + Pipeline)
├── .dockerignore               # Docker build exclusions
├── .env.example                # Template for environment variables
├── .env                        # Local configuration
├── requirements.txt            # Python dependencies (fastapi, uvicorn, sqlalchemy, requests, etc.)
├── run_ui.sh                   # One-click launcher for Studio UI + Mock Salesforce server
├── web_server.py               # FastAPI backend server with REST APIs & log streaming
├── static/                     # Databricks-inspired Single Page Application
│   └── index.html              # Frontend UI with SQL editor, schema explorer, & runner
├── pipeline.py                 # Core ETL pipeline orchestrator
├── scheduler.py                # Periodic sync scheduler with graceful shutdown
├── webhook.py                  # Webhook alerting module (Slack, Discord, generic HTTP)
├── salesforce_client.py        # Salesforce REST client (Password & JWT Bearer flows)
├── db.py                       # SQLAlchemy database layer, history diffs, and upserts
├── mock_salesforce_api.py      # Standalone Mock Salesforce REST server (OAuth + SOQL)
├── seed_data.py                # Dummy CRM Account, Contact, and Opportunity generator
├── generate_jwt_keys.sh        # RSA keypair & certificate generator for JWT auth
├── setup_postgres.sh           # Automated PostgreSQL installer and setup for macOS
├── test_pipeline.py            # Automated test suite (end-to-end tests)
└── salesforce_mock_data.json   # Seeded dummy CRM data
```

---

## Database Schemas & History Tracking

### Core Data Tables
- **`sf_accounts`**: Stores account business data (id, name, type, industry, annual_revenue, phone, website, billing_city, etc.)
- **`sf_contacts`**: Stores related contacts (id, account_id, first_name, last_name, email, phone, title)
- **`sf_opportunities`**: Stores sales deals (id, account_id, name, stage_name, amount, probability, close_date)

### Audit & History Tables
- **`sf_field_history`**: Tracks exact field changes over time:
  ```sql
  id SERIAL PRIMARY KEY,
  object_type VARCHAR(50),    -- 'Account', 'Contact', 'Opportunity'
  record_id VARCHAR(18),      -- Salesforce Record ID
  field_name VARCHAR(100),    -- e.g. 'annual_revenue', 'stage_name'
  old_value TEXT,             -- Previous value
  new_value TEXT,             -- Updated value
  changed_at TIMESTAMPTZ,     -- Salesforce LastModifiedDate
  synced_at TIMESTAMPTZ       -- Timestamp logged to database
  ```
- **`sf_sync_history`**: Tracks pipeline execution runs:
  ```sql
  id SERIAL PRIMARY KEY,
  status VARCHAR(20),         -- 'SUCCESS', 'FAILED'
  started_at TIMESTAMPTZ,
  completed_at TIMESTAMPTZ,
  duration_seconds FLOAT,
  accounts_synced INT,
  contacts_synced INT,
  opportunities_synced INT,
  history_changes_logged INT,
  error_message TEXT
  ```

---

## ⚡ Pipeline Studio (Databricks-Style Web UI)

Pipeline Studio provides a sleek, dark-themed graphical interface to inspect, test, orchestrate, and query the entire pipeline:

1. **Workspace Overview**: Real-time KPI tiles (Accounts, Contacts, Opportunities, and Field Diffs), architecture diagram, and pipeline health checks.
2. **Connection Manager**: Ping & authenticate both Salesforce (Mock / Live Org) and Database (PostgreSQL / SQLite) with live latency benchmarks and credential configuration.
3. **Integration Job Runner**: Trigger on-demand sync jobs, select objects to sync, watch real-time step progress and console logs, and review run history from `sf_sync_history`.
4. **SQL Query Studio (Databricks Workbench)**:
   - **Schema Explorer**: Interactive tree browser of tables, column types, and record counts.
   - **SQL Editor**: CodeMirror editor with syntax coloring, query templates, and keyboard shortcuts (`Cmd/Ctrl + Enter`).
   - **Results Grid**: Formatted interactive table with sorting, search filtering, NULL badges, raw JSON modal inspection, and CSV export.
5. **Change Audit Trail**: Dedicated diff viewer inspecting `sf_field_history` (old value vs. new value).
6. **Mock Playground**: One-click record mutator to test real-time delta sync and change history tracking live.

### Launching the Studio UI:

```bash
# Start both Mock Salesforce API and Web Studio UI with one command:
./run_ui.sh
```

Then open your browser to **[http://localhost:8000](http://localhost:8000)** (or view Swagger API docs at **[http://localhost:8000/docs](http://localhost:8000/docs)**).

---

## Running with Docker (Recommended)

Run the entire stack in isolated containers with persistent PostgreSQL storage:

```bash
# Build and launch PostgreSQL, Mock Salesforce API, and Scheduler
docker compose up --build
```

- PostgreSQL runs with a persistent volume (`postgres_data`), ensuring data survives container restarts.
- To run a one-time sync instead of the scheduler:
  ```bash
  docker compose run --rm pipeline python pipeline.py
  ```

To query the database inside Docker:
```bash
docker compose exec postgres psql -U postgres -d salesforce_crm -c "SELECT * FROM sf_field_history ORDER BY id DESC LIMIT 10;"
```

---

## Local Development (Without Docker)

### 1. Set Up Virtual Environment & Dependencies
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 2. Generate Dummy CRM Data
```bash
python seed_data.py
```

### 3. Start Mock Salesforce REST Server
```bash
python mock_salesforce_api.py &
```

### 4. Run the Pipeline
```bash
# Run one-off sync
python pipeline.py

# Or run on periodic schedule
python scheduler.py
```

### 5. Run Automated Tests
```bash
python test_pipeline.py
```

---

## 📦 Salesforce Bulk API 2.0 (High Volume Extraction)

For enterprise Salesforce orgs containing large datasets (>10,000 to millions of records), the pipeline provides native support for **Salesforce Bulk API 2.0**:

- **Asynchronous Execution**: Submits an asynchronous query job to `/services/data/v59.0/jobs/query` that Salesforce processes in parallel.
- **CSV Result Streaming**: Streams RFC 4180 compliant CSV batches directly into the transformation and upsert engine.
- **Quota Efficiency**: Consumes only 1 Bulk API query credit per job rather than hundreds of REST API pagination requests.
- **Zero Configuration Fallback**: If using the local mock server (`USE_MOCK_SALESFORCE=true`), Bulk API 2.0 endpoints are fully mocked with CSV streaming.

### How to Enable:

1. **In the UI Studio**: Check the **"Bulk API 2.0"** checkbox in the Job Runner toolbar, or set **Extraction Engine** to `Bulk API 2.0` in the Connection Manager.
2. **In `.env`**: Set `USE_BULK_API=true`.
3. **In Python Code**:
   ```python
   from pipeline import SalesforceETLPipeline

   # Initialize pipeline with Bulk API 2.0
   pipeline = SalesforceETLPipeline(use_bulk_api=True)
   pipeline.run()
   ```

---

## Webhook Notifications

To receive sync alerts in Slack or Discord, set `WEBHOOK_URL` in your `.env` file:

- **Slack**: Create an Incoming Webhook in your Slack workspace and paste the URL:
  ```ini
  WEBHOOK_URL=https://hooks.slack.com/services/YOUR_WORKSPACE/YOUR_CHANNEL/YOUR_SECRET_TOKEN
  ```
- **Discord**: Create a Webhook in Channel Settings -> Integrations and paste the URL:
  ```ini
  WEBHOOK_URL=https://discord.com/api/webhooks/YOUR_WEBHOOK_ID/YOUR_WEBHOOK_TOKEN
  ```
- **Custom / Generic**: Any URL accepting JSON `POST` requests.

---

## Authentication: Password Flow vs. JWT Bearer Flow

### Method 1: OAuth 2.0 Username-Password Flow (Default)
In `.env`:
```ini
AUTH_METHOD=password
SALESFORCE_LOGIN_URL=https://login.salesforce.com
SALESFORCE_CLIENT_ID=your_connected_app_client_id
SALESFORCE_CLIENT_SECRET=your_connected_app_client_secret
SALESFORCE_USERNAME=your_username@developer.org
SALESFORCE_PASSWORD=your_password
SALESFORCE_SECURITY_TOKEN=your_security_token
```

### Method 2: OAuth 2.0 JWT Bearer Flow (Enterprise / Headless)
This method signs requests with an RSA certificate. It never expires and does not require security tokens or passwords.

1. Generate RSA keypair:
   ```bash
   ./generate_jwt_keys.sh
   ```
2. In Salesforce Setup:
   - Go to **App Manager** -> Edit your Connected App.
   - Check **Use digital signatures** and upload `server.crt`.
   - Under **Manage** -> **Edit Policies**, set **Permitted Users** to *"Admin approved users are pre-authorized"*.
   - Assign your profile or a permission set to the app.
3. In `.env`:
   ```ini
   AUTH_METHOD=jwt
   SALESFORCE_LOGIN_URL=https://login.salesforce.com
   SALESFORCE_CLIENT_ID=your_connected_app_consumer_key
   SALESFORCE_USERNAME=your_username@developer.org
   SALESFORCE_JWT_KEY_FILE=server.key
   ```

---

## Connecting to a Real Salesforce Developer Account

1. Sign up for a free developer account at [https://developer.salesforce.com/signup](https://developer.salesforce.com/signup).
2. Go to **Setup** -> **App Manager** -> **New Connected App**.
3. Enable OAuth settings, grant `api` and `refresh_token, offline_access` scopes.
4. Copy your Consumer Key and Consumer Secret into `.env`.
5. Set `USE_MOCK_SALESFORCE=false` in `.env`.
6. Run `python pipeline.py`.
