import smtplib

import pytest
from study_app.config import build_settings
from study_app.services.email import (
    EmailDeliveryError,
    InMemoryEmailSender,
    SMTPEmailSender,
    TeeEmailSender,
    build_email_sender,
    build_password_reset_email,
)


def test_build_email_sender_uses_memory_only_in_test() -> None:
    settings = build_settings(environment="test")

    sender = build_email_sender(settings, outbox=[])

    assert isinstance(sender, InMemoryEmailSender)


def test_build_email_sender_uses_memory_only_in_development_without_smtp() -> None:
    settings = build_settings(environment="development", smtp_host=None)

    sender = build_email_sender(settings, outbox=[])

    assert isinstance(sender, InMemoryEmailSender)


def test_build_email_sender_tees_to_memory_and_smtp_in_development_with_smtp() -> None:
    settings = build_settings(environment="development", smtp_host="smtp.example.test")

    sender = build_email_sender(settings, outbox=[])

    assert isinstance(sender, TeeEmailSender)
    assert isinstance(sender._senders[0], SMTPEmailSender)
    assert isinstance(sender._senders[1], InMemoryEmailSender)


def test_build_email_sender_uses_smtp_only_in_production() -> None:
    settings = build_settings(
        environment="production",
        debug=False,
        password_salt="not-change-me",
        allowed_origins=("https://example.test",),
        public_app_base_url="https://example.test",
        smtp_host="smtp.example.test",
    )

    sender = build_email_sender(settings, outbox=[])

    assert isinstance(sender, SMTPEmailSender)


def test_build_password_reset_email_uses_configured_ttl() -> None:
    _subject, body = build_password_reset_email(
        display_name="Rater One",
        reset_url="https://example.test/reset-password#token=token",
        ttl_minutes=15,
    )

    assert "within 15 minutes" in body


def test_smtp_sender_wraps_authentication_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = build_settings(
        environment="production",
        debug=False,
        password_salt="not-change-me",
        allowed_origins=("https://example.test",),
        public_app_base_url="https://example.test",
        smtp_host="smtp.example.test",
        smtp_port=587,
        smtp_username="mailer@example.test",
        smtp_password="secret",
    )
    sender = SMTPEmailSender(settings)

    class FakeSMTP:
        def __init__(self, host: str, port: int) -> None:
            self.host = host
            self.port = port

        def __enter__(self) -> "FakeSMTP":
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def starttls(self, *, context) -> None:
            return None

        def login(self, username: str, password: str) -> None:
            raise smtplib.SMTPAuthenticationError(535, b"bad credentials")

        def send_message(self, message) -> None:
            return None

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)

    with pytest.raises(EmailDeliveryError, match="Email delivery failed."):
        sender.send_message(
            kind="password_reset",
            to_email="rater@example.test",
            subject="Reset password",
            text_body="Reset link",
        )


def test_smtp_sender_adds_html_alternative(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = build_settings(
        environment="production",
        debug=False,
        password_salt="not-change-me",
        allowed_origins=("https://example.test",),
        public_app_base_url="https://example.test",
        smtp_host="smtp.example.test",
        smtp_port=587,
    )
    sender = SMTPEmailSender(settings)
    sent_messages = []

    class FakeSMTP:
        def __init__(self, host: str, port: int) -> None:
            self.host = host
            self.port = port

        def __enter__(self) -> "FakeSMTP":
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def starttls(self, *, context) -> None:
            return None

        def send_message(self, message) -> None:
            sent_messages.append(message)

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)

    sender.send_message(
        kind="rater_status",
        to_email="rater@example.test",
        subject="Status",
        text_body="Plain status",
        html_body="<table><tr><td>Status</td></tr></table>",
    )

    assert len(sent_messages) == 1
    message = sent_messages[0]
    assert message.is_multipart()
    body_parts = message.get_body(preferencelist=("plain", "html"))
    assert body_parts is not None
    assert message.get_body(preferencelist=("plain",)).get_content().strip() == "Plain status"
    assert "<table>" in message.get_body(preferencelist=("html",)).get_content()
