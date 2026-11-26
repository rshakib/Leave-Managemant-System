"""Email delivery backends (console, file, and SMTP)."""

import logging
import smtplib
import ssl
import threading
import uuid
from dataclasses import dataclass, field
from email.message import EmailMessage
from pathlib import Path

from app.core.config import settings
from app.services.email_rules import sanitize_header

logger = logging.getLogger(__name__)

# Protected recipient addresses suppressed from automated/demo delivery.
PROTECTED_RECIPIENT_EMAILS: frozenset[str] = frozenset({
    "raton.hosen@solshare.com",
    "ishtiaque.ahmed@solshare.com",
})


class MailerError(RuntimeError):
    pass


@dataclass(frozen=True)
class Message:
    to: list[str]
    cc: list[str] = field(default_factory=list)
    subject: str = ""
    text: str = ""
    html: str = ""


def validate_config() -> None:
    backend = settings.email_backend.lower()
    if backend not in ("console", "file", "smtp"):
        raise MailerError(
            f"Unknown EMAIL_BACKEND '{settings.email_backend}' "
            "(use console, file or smtp)."
        )
    if backend == "smtp" and not settings.smtp_host:
        raise MailerError("EMAIL_BACKEND=smtp but SMTP_HOST is empty.")


def _build(message: Message) -> EmailMessage:
    email = EmailMessage()
    email["Subject"] = sanitize_header(message.subject)
    email["From"] = sanitize_header(settings.email_from)
    email["To"] = ", ".join(sanitize_header(address) for address in message.to)
    if message.cc:
        email["Cc"] = ", ".join(sanitize_header(address) for address in message.cc)
    email.set_content(message.text)
    email.add_alternative(message.html, subtype="html")
    return email


def _send_console(email: EmailMessage) -> None:
    logger.info(
        "EMAIL (console) to=%s cc=%s subject=%s",
        email.get("To"),
        email.get("Cc") or "-",
        email.get("Subject"),
    )
    body = email.get_body(preferencelist=("plain",))
    if body is not None:
        logger.info("EMAIL body:\n%s", body.get_content())


def _send_file(email: EmailMessage) -> None:
    directory = settings.email_outbox_dir
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{uuid.uuid4().hex}.eml"
    path.write_bytes(bytes(email))


def _smtp_target() -> tuple[str, int]:
    return settings.smtp_host, settings.smtp_port


def _send_smtp(email: EmailMessage) -> None:
    host, port = _smtp_target()
    if not host:
        raise MailerError("EMAIL_BACKEND=smtp but SMTP_HOST is empty.")

    failures: list[BaseException] = []

    def deliver() -> None:
        try:
            if settings.smtp_ssl:
                client = smtplib.SMTP_SSL(host, port, timeout=15,
                                       context=ssl.create_default_context())
            else:
                client = smtplib.SMTP(host, port, timeout=15)
            with client:
                if settings.smtp_starttls and not settings.smtp_ssl:
                    client.starttls(context=ssl.create_default_context())
                if settings.smtp_user:
                    client.login(settings.smtp_user, settings.smtp_password)
                client.send_message(email)
        except BaseException as exc:  # noqa: BLE001
            failures.append(exc)

    thread = threading.Thread(target=deliver, daemon=True)
    thread.start()
    thread.join(timeout=20)
    if thread.is_alive():
        raise MailerError("SMTP send timed out after 20 seconds.")
    if failures:
        raise failures[0]


def send(message: Message) -> str:
    validate_config()
    backend = settings.email_backend.lower()

    override_recipient = (settings.email_override_recipient or "").strip()
    if override_recipient:
        original_to = list(message.to)
        original_cc = list(message.cc)
        logger.warning(
            "OVERRIDE EMAIL RECIPIENT ACTIVE: Redirecting email intended for %s (Cc: %s) exclusively to %s",
            original_to,
            original_cc,
            override_recipient,
        )
        safe_message = Message(
            to=[override_recipient],
            cc=[],
            subject=f"[OVERRIDE -> Orig To: {', '.join(original_to)}] {message.subject}",
            text=f"*** REDIRECTED EMAIL NOTICE ***\nOriginal Intended To: {', '.join(original_to)}\nOriginal Intended Cc: {', '.join(original_cc) or 'None'}\n\n" + message.text,
            html=f"<div style='background:#fef3c7;border:1px solid #f59e0b;padding:8px;margin-bottom:12px;font-size:12px;color:#92400e;border-radius:4px;'><strong>⚠️ EMAIL REDIRECTION ACTIVE</strong><br/>Original Intended Recipient(s): <strong>{', '.join(original_to)}</strong><br/>Original Cc: <strong>{', '.join(original_cc) or 'None'}</strong></div>" + message.html,
        )
        email = _build(safe_message)
        if backend == "console":
            _send_console(email)
        elif backend == "file":
            _send_file(email)
        else:
            _send_smtp(email)
        return backend

    filtered_to = [
        addr for addr in message.to
        if (addr or "").strip().lower() not in PROTECTED_RECIPIENT_EMAILS
    ]
    filtered_cc = [
        addr for addr in message.cc
        if (addr or "").strip().lower() not in PROTECTED_RECIPIENT_EMAILS
    ]

    dropped = [
        addr for addr in (list(message.to) + list(message.cc))
        if (addr or "").strip().lower() in PROTECTED_RECIPIENT_EMAILS
    ]
    if dropped:
        logger.warning(
            "BOSS EMAIL SAFETY GUARD: Filtered out protected address(es) %s from message '%s'",
            dropped,
            message.subject,
        )

    if not filtered_to and filtered_cc:
        filtered_to = [filtered_cc.pop(0)]

    if not filtered_to:
        logger.warning(
            "BOSS EMAIL SAFETY GUARD: No unblocked recipients remain for '%s'. Suppressing live send.",
            message.subject,
        )
        return "blocked_safety"

    safe_message = Message(
        to=filtered_to,
        cc=filtered_cc,
        subject=message.subject,
        text=message.text,
        html=message.html,
    )
    email = _build(safe_message)

    if backend == "console":
        _send_console(email)
    elif backend == "file":
        _send_file(email)
    else:
        _send_smtp(email)
    return backend
