#!/usr/bin/env bash
# ==============================================================================
# Salesforce to PostgreSQL Pipeline Studio Launcher
# Starts the Mock Salesforce API (if mock mode is active) and the Web Studio UI
# ==============================================================================

set -e

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

# Determine Python binary
if [ -f "$DIR/.venv/bin/python" ]; then
    PYTHON="$DIR/.venv/bin/python"
elif command -v python3 &>/dev/null; then
    PYTHON="python3"
else
    PYTHON="python"
fi

echo "=================================================================="
echo "⚡ Salesforce -> PostgreSQL Pipeline Studio"
echo "=================================================================="
echo "Using Python: $($PYTHON --version) ($PYTHON)"

# Load .env if present
if [ -f "$DIR/.env" ]; then
    export $(grep -v '^#' "$DIR/.env" | xargs 2>/dev/null) || true
fi

USE_MOCK="${USE_MOCK_SALESFORCE:-true}"
MOCK_PID=""

cleanup() {
    echo ""
    echo "Stopping Studio services..."
    if [ -n "$MOCK_PID" ] && kill -0 "$MOCK_PID" 2>/dev/null; then
        echo "Stopping Mock Salesforce API (PID: $MOCK_PID)..."
        kill "$MOCK_PID" 2>/dev/null || true
    fi
    exit 0
}

trap cleanup SIGINT SIGTERM EXIT

# 1. Start Mock Salesforce API if configured
if [ "$USE_MOCK" = "true" ] || [ "$USE_MOCK" = "1" ]; then
    MOCK_PORT="${MOCK_PORT:-8001}"
    if lsof -Pi :$MOCK_PORT -sTCP:LISTEN -t >/dev/null 2>&1; then
        echo "✔ Mock Salesforce server is already running on port $MOCK_PORT"
    else
        echo "▶ Starting Mock Salesforce REST API server on port $MOCK_PORT..."
        $PYTHON "$DIR/mock_salesforce_api.py" > /dev/null 2>&1 &
        MOCK_PID=$!
        sleep 1
        echo "✔ Mock Salesforce API started (PID: $MOCK_PID, http://127.0.0.1:$MOCK_PORT)"
    fi
fi

# 2. Launch FastAPI Web Server & UI Studio
PORT="${PORT:-8000}"
echo ""
echo "=================================================================="
echo "🚀 Studio UI is live and ready!"
echo "👉 Open in your browser: http://localhost:$PORT"
echo "📖 Swagger API Docs:   http://localhost:$PORT/docs"
echo "=================================================================="
echo ""

exec $PYTHON "$DIR/web_server.py"
