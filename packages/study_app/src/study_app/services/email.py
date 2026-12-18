"""Email transport helpers."""

from __future__ import annotations

import re
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from ssl import create_default_context

from study_app.config import Settings

RESET_LINK_PATTERN = re.compile(r"https?://\S+")


@dataclass(frozen=True)
class OutboxMessage:
    kind: str
    to_email: str
    subject: str
    text_body: str
    html_body: str | None = None
    message_id: str | None = None


class EmailSender:
    def send_message(
        self,
        *,
        kind: str,
        to_email: str,
        subject: str,
        text_body: str,
        html_body: str | None = None,
        message_id: str | None = None,
    ) -> None:
        raise NotImplementedError


class EmailDeliveryError(RuntimeError):
    """Raised when email delivery fails for an operational reason."""


class InMemoryEmailSender(EmailSender):
    def __init__(self, outbox: list[OutboxMessage]) -> None:
        self._outbox = outbox

    def send_message(
        self,
        *,
        kind: str,
        to_email: str,
        subject: str,
        text_body: str,
        html_body: str | None = None,
        message_id: str | None = None,
    ) -> None:
        self._outbox.append(
            OutboxMessage(
                kind=kind,
                to_email=to_email,
                subject=subject,
                text_body=text_body,
                html_body=html_body,
                message_id=message_id,
            )
        )


class SMTPEmailSender(EmailSender):
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def send_message(
        self,
        *,
        kind: str,
        to_email: str,
        subject: str,
        text_body: str,
        html_body: str | None = None,
        message_id: str | None = None,
    ) -> None:
        if not self._settings.smtp_host:
            raise EmailDeliveryError("SMTP host is not configured.")
        message = EmailMessage()
        from_display = f"{self._settings.smtp_from_name} <{self._settings.smtp_from_email}>"
        message["From"] = from_display
        message["To"] = to_email
        message["Subject"] = subject
        if message_id is not None:
            message["Message-ID"] = message_id
        message.set_content(text_body)
        if html_body is not None:
            message.add_alternative(html_body, subtype="html")

        tls_mode = self._settings.smtp_tls_mode.lower()
        try:
            if tls_mode == "ssl":
                with smtplib.SMTP_SSL(
                    self._settings.smtp_host,
                    self._settings.smtp_port,
                    context=create_default_context(),
                ) as server:
                    self._login(server)
                    server.send_message(message)
                return

            with smtplib.SMTP(self._settings.smtp_host, self._settings.smtp_port) as server:
                if tls_mode == "starttls":
                    server.starttls(context=create_default_context())
                self._login(server)
                server.send_message(message)
        except (OSError, smtplib.SMTPException) as exc:
            raise EmailDeliveryError("Email delivery failed.") from exc

    def _login(self, server: smtplib.SMTP) -> None:
        if self._settings.smtp_username:
            server.login(self._settings.smtp_username, self._settings.smtp_password or "")


class TeeEmailSender(EmailSender):
    def __init__(self, *senders: EmailSender) -> None:
        self._senders = senders

    def send_message(
        self,
        *,
        kind: str,
        to_email: str,
        subject: str,
        text_body: str,
        html_body: str | None = None,
        message_id: str | None = None,
    ) -> None:
        for sender in self._senders:
            sender.send_message(
                kind=kind,
                to_email=to_email,
                subject=subject,
                text_body=text_body,
                html_body=html_body,
                message_id=message_id,
            )


def build_email_sender(settings: Settings, *, outbox: list[OutboxMessage]) -> EmailSender:
    if settings.environment == "test":
        return InMemoryEmailSender(outbox)
    if settings.environment == "development":
        if settings.smtp_host:
            return TeeEmailSender(SMTPEmailSender(settings), InMemoryEmailSender(outbox))
        return InMemoryEmailSender(outbox)
    return SMTPEmailSender(settings)


def build_password_reset_email(
    *,
    display_name: str,
    reset_url: str,
    ttl_minutes: int,
) -> tuple[str, str]:
    subject = "Reset your ChatEHR Preop password"
    body = (
        f"Hello {display_name},\n\n"
        "A request was made to reset your ChatEHR Preop password.\n"
        f"Use this link within {ttl_minutes} minutes to choose a new password:\n\n{reset_url}\n\n"
        "If you did not request this, you can ignore this message."
    )
    return subject, body


def extract_first_link(text_body: str) -> str | None:
    match = RESET_LINK_PATTERN.search(text_body)
    if match is None:
        return None
    return match.group(0)
