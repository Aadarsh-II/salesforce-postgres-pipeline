"""
Pipeline Sync Scheduler
Periodically runs the Salesforce to PostgreSQL ETL pipeline at a configurable interval.
Supports graceful termination (SIGINT, SIGTERM) and webhook alerts.
"""

import logging
import os
import signal
import sys
import time
from datetime import datetime, timezone
from dotenv import load_dotenv

from pipeline import SalesforceETLPipeline

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("Scheduler")

load_dotenv()

running = True

def handle_exit(signum, frame):
    global running
    logger.info(f"Received exit signal ({signum}). Finishing current tasks and shutting down...")
    running = False

def run_scheduler():
    global running
    signal.signal(signal.SIGINT, handle_exit)
    signal.signal(signal.SIGTERM, handle_exit)

    interval_minutes = int(os.getenv("SYNC_INTERVAL_MINUTES", "15"))
    interval_seconds = max(interval_minutes * 60, 30)

    logger.info("==================================================")
    logger.info("Starting Salesforce Pipeline Scheduler")
    logger.info(f"Sync Interval: Every {interval_minutes} minute(s) ({interval_seconds}s)")
    logger.info("==================================================")

    while running:
        logger.info(f"Triggering scheduled sync at {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}...")
        try:
            pipeline = SalesforceETLPipeline()
            try:
                pipeline.run()
            finally:
                pipeline.db_manager.engine.dispose()
        except Exception as e:
            logger.error("Scheduled sync failed (%s). Next interval will retry.", type(e).__name__)

        logger.info(f"Next sync scheduled in {interval_minutes} minute(s). Sleeping...")

        # Sleep in small slices to respond promptly to termination signals
        for _ in range(interval_seconds):
            if not running:
                break
            time.sleep(1)

    logger.info("Scheduler has stopped cleanly.")

if __name__ == "__main__":
    run_scheduler()
