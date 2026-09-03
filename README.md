# Salesforce CRM to PostgreSQL Data Pipeline

A modular Python-based ETL pipeline designed to extract CRM business data (Accounts, Contacts, Opportunities) from Salesforce using RESTful APIs and store them idempotently in a local PostgreSQL database.

Documents, files, and binary attachments are strictly excluded to keep the pipeline fast, lightweight, and focused purely on structured relational CRM data.

---

## Features

- **Salesforce REST API Integration**:
  - OAuth 2.0 Password Flow / Connected App authorization.
  - SOQL query execution with automatic pagination handling (`nextRecordsUrl`).
  - Strict data-only filtering (excludes `Attachment`, `ContentVersion`, and binary blobs).
- **PostgreSQL Database Storage**:
  - Structured schemas for `sf_accounts`, `sf_contacts`, and `sf_opportunities`.
  - Idempotent upserts (`ON CONFLICT (id) DO UPDATE ...`) preventing duplicate records on subsequent runs.
  - Automatic zero-config fallback to SQLite if PostgreSQL service is not yet running locally.
- **Ready-to-Use Mock Salesforce REST API**:
  - Fully functional local mock server (`mock_salesforce_api.py`) simulating Salesforce OAuth and SOQL REST endpoints.
  - Includes a dummy CRM data generator (`seed_data.py`) for instant offline development and testing.

---

## Directory Structure

```
salesforce-postgres-pipeline/
├── requirements.txt            # Python dependencies (requests, sqlalchemy, psycopg2-binary, etc.)
├── Dockerfile                  # Container definition for pipeline and mock services
├── docker-compose.yml          # Multi-container orchestration (PostgreSQL + Mock API + Pipeline)
├── .dockerignore               # Docker build exclusions
├── .env.example                # Template for environment variables
├── .env                        # Local configuration
├── mock_salesforce_api.py      # Standalone Mock Salesforce REST server (OAuth + SOQL)
├── seed_data.py                # Dummy CRM Account, Contact, and Opportunity generator
├── salesforce_client.py        # Salesforce REST API client (OAuth2, queries, pagination)
├── db.py                       # SQLAlchemy database layer with idempotent upserts
├── pipeline.py                 # Core ETL pipeline orchestrator
├── setup_postgres.sh           # Automated PostgreSQL installer and setup for macOS
├── test_pipeline.py            # End-to-end automated test suite
└── salesforce_mock_data.json   # Seeded dummy CRM data
```

---

## Running with Docker (Recommended)

Run the entire stack (PostgreSQL database with persistent local storage, mock Salesforce API, and ETL pipeline) in Docker containers with a single command:

```bash
# Start PostgreSQL, Mock Salesforce API, and run the ETL pipeline
docker compose up --build
```

The database volume `postgres_data` ensures that all extracted CRM data is saved persistently on your local machine even when containers stop.

To inspect data inside the PostgreSQL container:
```bash
docker compose exec postgres psql -U postgres -d salesforce_crm -c "SELECT id, name, industry, annual_revenue FROM sf_accounts;"
```

---

## Quick Start (Offline / Mock Mode)

You can run and test the complete pipeline immediately without waiting for a Salesforce account:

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

### 3. Start Mock Salesforce REST Server (in background or separate terminal)
```bash
python mock_salesforce_api.py &
```

### 4. Run the ETL Pipeline
```bash
python pipeline.py
```

### 5. Run Automated Tests
```bash
python test_pipeline.py
```

---

## Setting Up PostgreSQL Locally

If you don't already have PostgreSQL running on your Mac:

```bash
# Automated setup (installs PostgreSQL 16 via Homebrew, starts service, creates salesforce_crm database)
./setup_postgres.sh
```

Or manually:
```bash
brew install postgresql@16
brew services start postgresql@16
createdb salesforce_crm
```

Update your `.env` file:
```ini
DATABASE_URL=postgresql://<your_username>@localhost:5432/salesforce_crm
```

---

## Connecting to a Real Salesforce Account

To connect this pipeline to a real Salesforce instance:

### Step 1: Get a Free Salesforce Developer Edition Org
1. Sign up for a free developer account at [https://developer.salesforce.com/signup](https://developer.salesforce.com/signup).
2. Complete email verification and set your password.

### Step 2: Create a Connected App in Salesforce
1. Go to **Setup** (gear icon in top right) -> **App Manager**.
2. Click **New Connected App**.
3. Fill in:
   - **Connected App Name**: `Data Pipeline Integration`
   - **Contact Email**: your email
   - Check **Enable OAuth Settings**
   - **Callback URL**: `https://login.salesforce.com/services/oauth2/success` (or `http://localhost:8001/callback`)
   - **Selected OAuth Scopes**: `Manage user data via APIs (api)`, `Perform requests at any time (refresh_token, offline_access)`
4. Save the Connected App (wait ~2-5 minutes for it to activate).
5. Click **Manage Consumer Details** to view and copy your:
   - **Consumer Key** (`SALESFORCE_CLIENT_ID`)
   - **Consumer Secret** (`SALESFORCE_CLIENT_SECRET`)

### Step 3: Get Your Security Token
1. Click your user avatar in the top right -> **Settings**.
2. Navigate to **My Personal Information** -> **Reset My Security Token**.
3. Check your email for the new security token.

### Step 4: Update `.env`
Edit your `.env` file:
```ini
USE_MOCK_SALESFORCE=false
SALESFORCE_LOGIN_URL=https://login.salesforce.com
SALESFORCE_CLIENT_ID=your_consumer_key_here
SALESFORCE_CLIENT_SECRET=your_consumer_secret_here
SALESFORCE_USERNAME=your_salesforce_username
SALESFORCE_PASSWORD=your_salesforce_password
SALESFORCE_SECURITY_TOKEN=your_security_token_here
```

### Step 5: Run the Pipeline against Real Salesforce
```bash
python pipeline.py
```
