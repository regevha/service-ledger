"""Fixed-message-ID reply adapters; folder writes are idempotent, SMTP is at least once."""
from __future__ import annotations

import base64
import hashlib
import os
import smtplib
import ssl
import tempfile
from email.message import EmailMessage
from email.policy import SMTP
from pathlib import Path
from typing import Protocol

from app.config import Settings
from app.services.gmail_api import GmailClient


def _message(from_address: str, to: str, subject: str, body: str, message_id: str, *,
             html: str | None = None, parent_id: str | None = None, unsubscribe: str | None = None) -> EmailMessage:
    message = EmailMessage(policy=SMTP)
    message['From'] = from_address
    message['To'] = to
    message['Subject'] = subject
    # Hash untrusted keys into a deterministic valid Message-ID with no header injection.
    key = hashlib.sha256(message_id.encode('utf-8')).hexdigest()
    message['Message-ID'] = f'<{key}@service-ledger.invalid>'
    message['Auto-Submitted'] = 'auto-replied'
    if parent_id:
        message['In-Reply-To'] = parent_id
        message['References'] = parent_id
    if unsubscribe:
        message['List-Unsubscribe'] = f'<{unsubscribe}>'
    message.set_content(body)
    if html:
        message.add_alternative(html, subtype='html')
    return message


class Sender(Protocol):
    def send(self, to: str, subject: str, body: str, message_id: str, *,
             html: str | None = None, parent_id: str | None = None, unsubscribe: str | None = None,
             thread_id: str | None = None) -> None: ...


class FolderSender:
    def __init__(self, directory: str | Path, from_address: str):
        self.directory = Path(directory)
        self.from_address = from_address

    def send(self, to: str, subject: str, body: str, message_id: str, *,
             html: str | None = None, parent_id: str | None = None, unsubscribe: str | None = None,
             thread_id: str | None = None) -> None:
        message = _message(self.from_address, to, subject, body, message_id, html=html,
                           parent_id=parent_id, unsubscribe=unsubscribe)
        self.directory.mkdir(parents=True, exist_ok=True)
        key = hashlib.sha256(message_id.encode('utf-8')).hexdigest()
        # Publish only a complete file; a retry or concurrent send cannot replace it.
        output = tempfile.NamedTemporaryFile(dir=self.directory, delete=False)
        temporary = Path(output.name)
        try:
            with output:
                output.write(message.as_bytes())
                output.flush()
                os.fsync(output.fileno())
            # Windows requires the temporary file to be closed before publishing it.
            try:
                os.link(temporary, self.directory / f'{key}.eml')
            except FileExistsError:
                pass
        finally:
            temporary.unlink(missing_ok=True)


class SmtpSender:
    def __init__(self, settings: Settings):
        self.settings = settings

    def send(self, to: str, subject: str, body: str, message_id: str, *,
             html: str | None = None, parent_id: str | None = None, unsubscribe: str | None = None,
             thread_id: str | None = None) -> None:
        settings = self.settings
        message = _message(settings.email_intake_address, to, subject, body, message_id, html=html,
                           parent_id=parent_id, unsubscribe=unsubscribe)
        try:
            with smtplib.SMTP_SSL(settings.email_smtp_host, settings.email_smtp_port,
                                  context=ssl.create_default_context(), timeout=30) as client:
                client.login(settings.email_username.get_secret_value(), settings.email_app_password.get_secret_value())
                client.send_message(message)
        except Exception:
            raise RuntimeError('mail delivery failed') from None


class GmailSender:
    def __init__(self, settings: Settings):
        self.client = GmailClient(settings)
        self.from_address = settings.email_intake_address

    def send(self, to: str, subject: str, body: str, message_id: str, *,
             html: str | None = None, parent_id: str | None = None, unsubscribe: str | None = None,
             thread_id: str | None = None) -> None:
        message = _message(self.from_address, to, subject, body, message_id, html=html,
                           parent_id=parent_id, unsubscribe=unsubscribe)
        payload = {"raw": base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")}
        # Original mail is already in Trash when the receipt is sent. Gmail
        # requires the provider thread ID in addition to MIME reply headers.
        if parent_id and thread_id:
            payload["threadId"] = thread_id
        self.client.request("POST", "/messages/send", params={"fields": "id"}, json=payload)


def create_sender(settings: Settings) -> Sender:
    if settings.email_sender == 'folder':
        return FolderSender(settings.email_fake_outbox_dir, settings.email_intake_address)
    if settings.email_sender == 'gmail':
        return GmailSender(settings)
    return SmtpSender(settings)
