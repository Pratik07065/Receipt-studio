"""SMTP / Gmail email dispatcher with safe dry-run support."""

import logging
import smtplib
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Any

from backend.config import Settings

logger = logging.getLogger(__name__)


class SMTPMailer:
    """Dispatches formal expense summaries via SMTP/Gmail or simulated dry-run."""

    def __init__(self, settings: Settings):
        self.settings = settings

    def send_email(
        self,
        recipient_email: str,
        recipient_name: str,
        department: str,
        subject: str,
        markdown_body: str,
        html_body: str,
        dry_run: bool,
    ) -> dict[str, Any]:
        logged_at = datetime.now(UTC).isoformat()
        if dry_run:
            return {
                "recipient_name": recipient_name,
                "recipient_email": recipient_email,
                "department": department,
                "status": "sent",
                "error_message": None,
                "logged_at": logged_at,
            }

        if not self.settings.smtp_username or not self.settings.smtp_password:
            return {
                "recipient_name": recipient_name,
                "recipient_email": recipient_email,
                "department": department,
                "status": "failed",
                "error_message": "SMTP credentials are not configured.",
                "logged_at": logged_at,
            }

        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = self.settings.smtp_from_email or self.settings.smtp_username
        message["To"] = recipient_email
        message.set_content(f"Hello {recipient_name},\n\n{markdown_body}")
        message.add_alternative(html_body, subtype="html")

        try:
            with smtplib.SMTP(self.settings.smtp_host, self.settings.smtp_port, timeout=15) as smtp:
                if self.settings.smtp_use_tls:
                    smtp.starttls()
                smtp.login(self.settings.smtp_username, self.settings.smtp_password)
                smtp.send_message(message)
            return {
                "recipient_name": recipient_name,
                "recipient_email": recipient_email,
                "department": department,
                "status": "sent",
                "error_message": None,
                "logged_at": logged_at,
            }
        except (smtplib.SMTPException, OSError) as exc:
            logger.warning("SMTP dispatch failed for %s (%s)", recipient_email, type(exc).__name__)
            return {
                "recipient_name": recipient_name,
                "recipient_email": recipient_email,
                "department": department,
                "status": "failed",
                "error_message": f"SMTP delivery failed ({type(exc).__name__}).",
                "logged_at": logged_at,
            }

