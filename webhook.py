"""
Webhook Notification Module
Sends pipeline execution alerts to Slack, Discord, or generic HTTP webhook endpoints.
"""

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, Optional
import requests

logger = logging.getLogger(__name__)

class WebhookNotifier:
    def __init__(self, webhook_url: Optional[str] = None):
        self.webhook_url = webhook_url or os.getenv("WEBHOOK_URL", "")

    def send_notification(
        self,
        status: str,
        metrics: Dict[str, Any],
        error_message: Optional[str] = None
    ) -> bool:
        if not self.webhook_url:
            logger.debug("No WEBHOOK_URL configured, skipping notification.")
            return False

        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        is_success = status.upper() == "SUCCESS"
        status_emoji = "✅" if is_success else "❌"

        payload = self._build_payload(is_success, status_emoji, now_str, metrics, error_message)

        try:
            resp = requests.post(
                self.webhook_url,
                json=payload,
                headers={"Content-Type": "application/json"},
                timeout=10
            )
            if resp.status_code in (200, 201, 204):
                logger.info(f"Webhook notification sent successfully (status {resp.status_code}).")
                return True
            else:
                logger.warning(f"Webhook responded with HTTP {resp.status_code}: {resp.text}")
                return False
        except Exception as e:
            logger.warning(f"Failed to deliver webhook notification: {e}")
            return False

    def _build_payload(
        self,
        is_success: bool,
        emoji: str,
        timestamp: str,
        metrics: Dict[str, Any],
        error_message: Optional[str]
    ) -> Dict[str, Any]:
        url = self.webhook_url.lower()

        # Slack incoming webhook
        if "slack.com" in url:
            color = "#2eb886" if is_success else "#a30200"
            fields = [
                {"title": "Status", "value": f"{emoji} {metrics.get('status', 'SUCCESS')}", "short": True},
                {"title": "Duration", "value": f"{metrics.get('duration_seconds', 0):.2f}s", "short": True},
                {"title": "Accounts Synced", "value": str(metrics.get("accounts_synced", 0)), "short": True},
                {"title": "Contacts Synced", "value": str(metrics.get("contacts_synced", 0)), "short": True},
                {"title": "Opportunities Synced", "value": str(metrics.get("opportunities_synced", 0)), "short": True},
                {"title": "History Diffs Logged", "value": str(metrics.get("history_changes_logged", 0)), "short": True},
            ]
            if error_message:
                fields.append({"title": "Error", "value": error_message, "short": False})

            return {
                "text": f"{emoji} Salesforce to PostgreSQL Sync: {metrics.get('status', 'COMPLETED')}",
                "attachments": [{
                    "color": color,
                    "title": "Pipeline Execution Report",
                    "fields": fields,
                    "footer": f"Salesforce Pipeline • {timestamp}"
                }]
            }

        # Discord incoming webhook
        elif "discord.com" in url:
            color = 3066993 if is_success else 15158332
            fields = [
                {"name": "Duration", "value": f"{metrics.get('duration_seconds', 0):.2f}s", "inline": True},
                {"name": "Accounts", "value": str(metrics.get("accounts_synced", 0)), "inline": True},
                {"name": "Contacts", "value": str(metrics.get("contacts_synced", 0)), "inline": True},
                {"name": "Opportunities", "value": str(metrics.get("opportunities_synced", 0)), "inline": True},
                {"name": "History Diffs", "value": str(metrics.get("history_changes_logged", 0)), "inline": True},
            ]
            if error_message:
                fields.append({"name": "Error Details", "value": error_message, "inline": False})

            return {
                "content": f"{emoji} **Salesforce Pipeline {metrics.get('status', 'REPORT')}**",
                "embeds": [{
                    "title": "ETL Sync Results",
                    "color": color,
                    "fields": fields,
                    "timestamp": datetime.now(timezone.utc).isoformat()
                }]
            }

        # Generic JSON webhook
        return {
            "event": "salesforce_pipeline_sync",
            "status": "SUCCESS" if is_success else "FAILED",
            "timestamp": timestamp,
            "metrics": metrics,
            "error": error_message
        }
