"""Slack Webhook Notification Adapter."""

import logging
from typing import Any

import httpx

from app.integrations.notifications.base import NotificationAdapter, NotificationMessage

logger = logging.getLogger(__name__)


class SlackWebhookAdapter(NotificationAdapter):
    """Dispatches formatted alert blocks to a Slack incoming webhook."""

    def __init__(self, webhook_url: str | None = None, dry_run: bool = True):
        self.webhook_url = webhook_url
        self.dry_run = dry_run or (webhook_url is None)

    @property
    def channel_name(self) -> str:
        return "slack"

    def _build_slack_blocks(self, message: NotificationMessage) -> dict[str, Any]:
        severity_color = {
            "P1": "#E01E5A",  # Red
            "P2": "#ECB22E",  # Amber
            "P3": "#2EB886",  # Green
            "P4": "#4A154B",  # Purple
            "CRITICAL": "#E01E5A",
            "HIGH": "#E01E5A",
            "MEDIUM": "#ECB22E",
            "LOW": "#2EB886",
        }.get(message.severity.upper(), "#3AA3E3")

        return {
            "attachments": [
                {
                    "color": severity_color,
                    "blocks": [
                        {
                            "type": "header",
                            "text": {"type": "plain_text", "text": message.title, "emoji": True},
                        },
                        {
                            "type": "section",
                            "text": {"type": "mrkdwn", "text": message.body},
                        },
                        {
                            "type": "context",
                            "elements": [
                                {
                                    "type": "mrkdwn",
                                    "text": f"*Severity*: `{message.severity}` | *Source*: IncidentIQ System",
                                }
                            ],
                        },
                    ],
                }
            ]
        }

    async def send(self, message: NotificationMessage) -> bool:
        """Send message to Slack or log in dry-run mode."""
        payload = self._build_slack_blocks(message)

        if self.dry_run or not self.webhook_url:
            logger.info(f"[DRY RUN] Slack notification: '{message.title}' [{message.severity}]")
            return True

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.post(self.webhook_url, json=payload)
                return res.status_code == 200
        except Exception as e:
            logger.error(f"Failed to dispatch Slack notification: {e}")
            return False
