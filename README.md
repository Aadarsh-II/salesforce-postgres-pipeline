# Salesforce CRM to PostgreSQL Data Pipeline (v2.0)

A Python ETL pipeline designed to extract CRM business data (Accounts, Contacts, Opportunities) from Salesforce via RESTful APIs and store them idempotently in a local PostgreSQL database.

Documents, files, and binary attachments are strictly excluded to keep the pipeline fast, lightweight, and focused purely on structured relational CRM data.

---

## Before starting or upgrading

1. Use Python 3.11+ and install the updated requirements. For a new checkout, copy `.env.example` to `.env`. Keep existing credentials when upgrading.
2. Set a strong unique `STUDIO_ADMIN_PASSWORD`. Sign in as `admin`. Optionally set a different `STUDIO_VIEWER_PASSWORD` for `viewer`. An empty password disables that account. Only admins can edit or test connections, start jobs, or modify demo data. Viewers can read **all CRM data**, including raw payloads and history, when SQL is enabled.
3. Choose a dedicated database per Salesforce org. Keep demo and live data separate. For local development choose `DATABASE_URL=sqlite:///./demo.db` explicitly or configure PostgreSQL. Both `postgresql://` and `postgresql+psycopg2://` use psycopg2. Connection failure stops a run. The scheduler reconnects on the next interval. Review any old local SQLite file for data before switching destinations. There is no automatic migration.
4. For PostgreSQL SQL Studio, run `psql -v ON_ERROR_STOP=1 -f studio_reader.sql` against the CRM database as the pipeline owner with role creation privileges. For a fresh Compose volume this happens automatically. For an existing Compose volume with default credentials run `docker compose exec -T postgres psql -U postgres -d salesforce_crm -v ON_ERROR_STOP=1 < studio_reader.sql`. Keep `sf_studio_reader` dedicated to this purpose. The script grants access to existing CRM tables, and schema creation grants access to new ones.

Studio and the demo services bind to localhost by default. HTTP Basic requires TLS if accessed over a network. Keep the unauthenticated mock service private. Use a trusted TLS proxy and restrict access before sharing Studio. The workbench accepts one supported SELECT or UNION on CRM tables, caps output at 1,000 rows and applies a five-second execution budget. PostgreSQL uses a transaction-local reader role in a read-only transaction. Set `STUDIO_SQL_ENABLED=false` to disable both SQL and the audit viewer.

Connection changes affect everyone using the current Studio process until restart. Use one Studio worker. Server environment settings control scheduled runs, login endpoints and JWT keys. Test a live Salesforce connection before applying changes. Saving a database change checks connectivity and initializes its CRM tables. A blank password preserves the stored value when the host, port and user stay the same. A replacement PostgreSQL URL is write-only. Set the database URL on the server to select SQLite.

## What's New in v2.0

- ⚡ **Pipeline Studio Web UI (`run_ui.sh` / `web_server.py`)**: Databricks-inspired modern dark web workspace to manage connections, trigger integration runs with real-time logs, and explore CRM data using an interactive SQL query workbench.
- 📦 **Salesforce Bulk API 2.0 Support**: Asynchronous queries with paginated CSV results and bounded writes.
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

### Incremental sync for a large org

Select **Integration Job Runner → Sync mode → Incremental** for a single run. Set `SYNC_MODE=incremental` for the scheduler, CLI and Studio default. Compose passes this setting to both workers. The default remains `full`, with the existing REST/Bulk option. A full run leaves incremental checkpoints alone.

Before upgrading, stop older workers and verify that each database contains data from just one org. On first use the pipeline adds tables and binds the destination to the Salesforce org and user in the OAuth identity URL, or to the local mock. Old rows have no recorded provenance. Use a separate database for another identity, for a different mock dataset or after changing the integration user's scope. An existing checkpoint cannot detect changes to sharing rules.

- The first incremental run for each selected object reads the change feeds before opening a Bulk API 2.0 snapshot. It downloads up to 10,000 rows per page and commits in `BATCH_SIZE` groups. The next run rechecks the interval during the snapshot.
- Subsequent runs call [Get Updated](https://developer.salesforce.com/docs/platform/api-rest/guide/resources-getupdated.html) and [Get Deleted](https://developer.salesforce.com/docs/platform/api-rest/guide/resources-getdeleted.html). Live windows end at a whole UTC minute. A second run within the same covered minute can be idle. Mock runs support sub-minute changes. Changed IDs are [retrieved in groups of up to 2,000](https://resources.docs.salesforce.com/latest/latest/en-us/sfdc/pdf/api_rest.pdf#page=421). Large windows split on the Salesforce ID limit. If one minute exceeds that limit, the run fails with its last safe checkpoint intact.
- The checkpoint advances to the earlier safe coverage time only after the object's rows commit. Deletion events and the checkpoint commit together. The next attempt replays an interrupted window. Equal versions with unchanged mapped data produce no additional writes to CRM tables or audit entries. The initial Bulk load restarts if interrupted. Bulk polling has a five-minute timeout and attempts to cancel unfinished jobs. A stalled Salesforce coverage time leaves the checkpoint unchanged and shows the waiting object in run history. Other objects can still sync.
- Confirmed deletions appear in `sf_deletion_events` with object, ID, Salesforce deletion time and local run ID. Source rows are retained in the database. A deletion event records a point in time and a subsequent restore is possible. Missing visibility alone never marks a record deleted. A missing response triggers one more check for a concurrent deletion after a wait of up to a minute. Unexplained missing responses fail the run.
- If the checkpoint is too old or Salesforce has purged deletion history, the pipeline reloads visible records with Bulk and flags the gap on subsequent incremental runs for that object. Investigate retained IDs before using totals. The first incremental run also flags a gap if any rows already exist for that object, including after a partial bootstrap. A new dedicated database starts fresh coverage. No snapshot can reconstruct purged events.
- A database allows one sync writer across Studio, CLI and scheduler. After 15 minutes without a heartbeat a new run can take over, marking the abandoned run failed. Every batch and checkpoint checks ownership before committing.

**Execution Run History** shows each run's mode, Salesforce data request attempts (including Bulk polling and cleanup, excluding OAuth), downloaded records passed to transformation, records created or changed in mapped business fields, skipped rows and newly logged deletion events. Skips include stale rows, unchanged incremental replays and confirmed deleted IDs returned as null. These counts measure work performed. Salesforce billing can differ. A timestamp-only update can write a newer version without a business change. Older and abandoned jobs can lack usage totals.

### Compare Salesforce records before a report

Sign in as an admin and open **Overview → Salesforce comparison**. Choose **Opportunities**, **Accounts** or **Contacts**, then select **Compare** for that object. Switching objects clears the previous result. Each comparison reads only the selected records visible to the integration user over REST, even when the sync uses Bulk. This consumes Salesforce API quota. Studio compares IDs, mapped business fields and source timestamps without starting a sync or editing either system.

- **Missing in database** means an ID was visible in Salesforce only. **Not visible in Salesforce** can reflect permissions, a merge or a deletion. Investigate before removing anything.
- **Salesforce newer** and **Database newer** compare last-modified times. **Values differ** covers other mismatches, including missing database timestamps. Expand a category for up to three IDs and the names of differing fields.
- A match applies only to the observations during the displayed interval. Pagination can span live edits. The check excludes raw payloads and local sync timestamps. It cannot prove organization-wide coverage, historical accuracy or future freshness.

Each comparison supports up to 10,000 rows per side. Studio discards results if any page is incomplete, a tracked sync overlaps, connections change or a read returns after the 60-second deadline. PostgreSQL also limits each statement to 10 seconds. An unfinished RUNNING history entry blocks comparison. Check the worker before investigating a stuck run. A failed check clears the previous result.

After Overview has established a connection, POST an empty JSON object to `/api/reconcile/{object_key}` with `accounts`, `contacts` or `opportunities` as the key. Studio sends the connection ID from Overview in `X-Studio-Connection` to reject stale requests after settings change. Refresh Overview if Studio has restarted.

### Launching the Studio UI:

```bash
# Start both Mock Salesforce API and Web Studio UI with one command:
./run_ui.sh
```

Open [Studio](http://127.0.0.1:8000) and sign in with the configured account.

---

## Running with Docker (Recommended)

Run the entire stack in isolated containers with persistent PostgreSQL storage:

```bash
# Launch the database, mock service, scheduler and Studio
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
python3 -m venv .venv
source .venv/bin/activate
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
python -m unittest discover -v
```

Tests start temporary mock services on loopback and default to disposable SQLite files. Set `TEST_DATABASE_URL` to an **empty disposable PostgreSQL database** after running `studio_reader.sql` there to exercise PostgreSQL. The pipeline tests leave synthetic data in that database. The reconciliation tests require permission to create and drop their own isolated schemas. CI runs mismatch checks on both backends and locks an isolated PostgreSQL table to verify that a timed-out check returns no report and a retry works after the lock is released.

---

## Extraction, recovery and history

REST yields records one response page at a time. Full mode Bulk requests CSV pages with `maxRecords=BATCH_SIZE`. Both paths transform and write batches of 1–1,000 records (default 200). Each transaction compares current rows, skips older versions, writes accepted records and field differences, and checkpoints committed counts in `sf_sync_history`. A hard process stop can leave a RUNNING history row with the last committed counts. Check the worker before retrying.

In full mode retries rescan the selected objects. Incremental mode saves per-object checkpoints as described above. Replaying unchanged data adds no audit entries. Money is compared at column precision, empty optional fields become null, and literal text such as "null" stays text. The pipeline upserts by Salesforce ID. Missing records, including deleted or merged-away IDs, stay in the destination. Use a fresh demo database when regenerating fixtures or upgrading from 19-character mock IDs.

Compose reads `USE_BULK_API` and `BATCH_SIZE` for both the scheduler and Studio. Job Runner shows the effective mode and lets you override it for a run. Studio forwards demo changes to the mock API, which owns the fixture. Recreating that container restores the checked-in demo data.

### How to Enable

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
This method signs short-lived assertions with a private key. Renew the certificate before it expires. The generator writes to `~/.config/salesforce-pipeline` by default. Keep the private key outside the repository and image.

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
   SALESFORCE_JWT_KEY_FILE=${HOME}/.config/salesforce-pipeline/server.key
   ```

---

For Compose, set `SALESFORCE_JWT_KEY_FILE=/run/secrets/salesforce.key` and add a local `docker-compose.override.yml` to mount the key read-only in both services.

```yaml
services:
  pipeline:
    volumes:
      - ${HOME}/.config/salesforce-pipeline/server.key:/run/secrets/salesforce.key:ro
  studio-ui:
    volumes:
      - ${HOME}/.config/salesforce-pipeline/server.key:/run/secrets/salesforce.key:ro
```

## Connecting to a Real Salesforce Developer Account

1. Sign up for a free developer account at [https://developer.salesforce.com/signup](https://developer.salesforce.com/signup).
2. Go to **Setup** -> **App Manager** -> **New Connected App**.
3. Enable OAuth settings, grant `api` and `refresh_token, offline_access` scopes.
4. Copy your Consumer Key and Consumer Secret into `.env`.
5. Set `USE_MOCK_SALESFORCE=false` in `.env`.
6. Run `python pipeline.py`.
