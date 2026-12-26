"""Email Notification Adapter Interface and Standard SMTP Dispatcher."""

import asyncio
import logging
import smtplib
import ssl
from datetime import UTC, datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from html import escape

from app.core.config import settings
from app.integrations.notifications.base import NotificationAdapter, NotificationMessage

logger = logging.getLogger(__name__)


class EmailNotificationAdapter(NotificationAdapter):
    """Adapter for dispatching email notifications via standard SMTP or transactional server."""

    def __init__(
        self,
        smtp_host: str | None = None,
        smtp_port: int | None = None,
        smtp_user: str | None = None,
        smtp_password: str | None = None,
        smtp_tls: bool | None = None,
        from_email: str | None = None,
        dry_run: bool | None = None,
    ):
        self.smtp_host = smtp_host if smtp_host is not None else settings.SMTP_HOST
        self.smtp_port = smtp_port if smtp_port is not None else settings.SMTP_PORT
        self.smtp_user = (
            smtp_user if smtp_user is not None else (settings.SMTP_USER or settings.SMTP_USERNAME)
        )
        self.smtp_password = smtp_password if smtp_password is not None else settings.SMTP_PASSWORD
        self.smtp_tls = smtp_tls if smtp_tls is not None else settings.SMTP_TLS
        self.from_email = from_email or settings.SMTP_FROM
        self.dry_run = (
            dry_run
            if dry_run is not None
            else (settings.NOTIFICATION_DRY_RUN or not self.smtp_host)
        )

    @property
    def channel_name(self) -> str:
        return "email"

    def _build_html_email(self, recipient: str, message: NotificationMessage) -> str:
        """Construct a clean, responsive HTML email template for incident alerts."""
        sev = (message.severity or "P3").upper()
        if sev in ["P1", "CRITICAL"]:
            badge_bg = "#fee2e2"
            badge_color = "#991b1b"
            border_color = "#ef4444"
        elif sev in ["P2", "HIGH"]:
            badge_bg = "#fef3c7"
            badge_color = "#92400e"
            border_color = "#f59e0b"
        elif sev in ["RESOLVED"]:
            badge_bg = "#dcfce7"
            badge_color = "#166534"
            border_color = "#22c55e"
        else:
            badge_bg = "#e0e7ff"
            badge_color = "#3730a3"
            border_color = "#6366f1"

        now_str = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
        formatted_body = escape(message.body).replace("\n", "<br/>")

        return f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background-color: #f8fafc; margin: 0; padding: 24px; color: #1e293b; }}
    .container {{ max-width: 600px; margin: 0 auto; background: #ffffff; border-radius: 8px; border: 1px solid #e2e8f0; overflow: hidden; box-shadow: 0 1px 3px rgba(0,0,0,0.05); }}
    .header {{ padding: 20px 24px; border-bottom: 1px solid #e2e8f0; background: #fdfdfd; }}
    .badge {{ display: inline-block; padding: 4px 10px; font-size: 12px; font-weight: 700; border-radius: 4px; background-color: {badge_bg}; color: {badge_color}; }}
    .title {{ font-size: 18px; font-weight: 700; margin-top: 12px; color: #0f172a; }}
    .content {{ padding: 24px; border-left: 4px solid {border_color}; }}
    .body-text {{ font-size: 14px; line-height: 1.6; color: #334155; margin-bottom: 20px; }}
    .footer {{ padding: 16px 24px; background: #f8fafc; border-top: 1px solid #e2e8f0; font-size: 12px; color: #64748b; }}
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <span class="badge">{sev}</span>
      <div class="title">{escape(message.title)}</div>
    </div>
    <div class="content">
      <div class="body-text">{formatted_body}</div>
    </div>
    <div class="footer">
      <strong>IncidentIQ</strong> Autonomous Incident Response &bull; Triggered at {now_str}
    </div>
  </div>
</body>
</html>"""

    async def send(self, message: NotificationMessage) -> bool:
        """Send a notification message via SMTP with multipart plain text & HTML."""
        if not settings.NOTIFICATION_ENABLED:
            logger.info("Notifications globally disabled in settings; skipping email dispatch")
            return True

        recipient = message.target_channel or settings.NOTIFICATION_DEFAULT_RECIPIENT

        host = self.smtp_host
        if self.dry_run or not host:
            logger.info(
                f"[DRY RUN] Email notification to {recipient}: '{message.title}' [{message.severity}]"
            )
            return True

        msg = MIMEMultipart("alternative")
        msg["Subject"] = f"[{message.severity.upper()}] {message.title} — IncidentIQ"
        msg["From"] = self.from_email
        msg["To"] = recipient
        if message.metadata and message.metadata.get("delivery_id"):
            msg["Message-ID"] = f"<{message.metadata['delivery_id']}@incidentiq.local>"

        # Plain text alternative
        plain_text = f"IncidentIQ Alert: [{message.severity.upper()}]\n{message.title}\n\n{message.body}\n\n--\nIncidentIQ Platform"
        msg.attach(MIMEText(plain_text, "plain", "utf-8"))

        # HTML alternative
        html_content = self._build_html_email(recipient, message)
        msg.attach(MIMEText(html_content, "html", "utf-8"))

        def _send_sync() -> None:
            with smtplib.SMTP(host, self.smtp_port, timeout=10) as server:
                if self.smtp_tls:
                    server.starttls(context=ssl.create_default_context())
                if self.smtp_user and self.smtp_password:
                    server.login(self.smtp_user, self.smtp_password)
                server.send_message(msg)

        try:
            logger.info(
                f"Dispatching SMTP notification to {recipient} via {self.smtp_host}:{self.smtp_port}"
            )
            await asyncio.to_thread(_send_sync)
            logger.info(f"Successfully dispatched SMTP notification to {recipient}")
            return True
        except Exception as e:
            logger.error(
                f"Failed to dispatch email notification via SMTP to {recipient}: {e}",
                exc_info=True,
            )
            return False
