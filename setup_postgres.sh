#!/usr/bin/env bash
set -e

echo "=== Setting up PostgreSQL for Salesforce Pipeline ==="

# Check Homebrew
if ! command -v brew &>/dev/null; then
    echo "Error: Homebrew is required to install PostgreSQL automatically."
    echo "Please install Homebrew from https://brew.sh or install PostgreSQL manually."
    exit 1
fi

# Check if PostgreSQL is installed
if ! command -v psql &>/dev/null; then
    echo "PostgreSQL not found. Installing postgresql@16 via Homebrew..."
    brew install postgresql@16
    brew link --overwrite postgresql@16 --force
fi

echo "Starting PostgreSQL service..."
brew services start postgresql@16 || true

echo "Waiting for PostgreSQL service to accept connections..."
for i in {1..10}; do
    if pg_isready -h localhost -p 5432 &>/dev/null; then
        echo "PostgreSQL is ready!"
        break
    fi
    sleep 1
done

# Create user & database if not exists
echo "Checking/creating database 'salesforce_crm'..."
createdb -h localhost salesforce_crm 2>/dev/null || echo "Database 'salesforce_crm' already exists or created."

echo "=== PostgreSQL setup complete! ==="
echo "Connection URL: postgresql://$(whoami)@localhost:5432/salesforce_crm"
