FROM python:3.11-slim

WORKDIR /app

# Install system libraries needed for psycopg2 compilation if needed and curl for health checks
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application source code
COPY . .

# By default, run the ETL pipeline
CMD ["python", "pipeline.py"]
