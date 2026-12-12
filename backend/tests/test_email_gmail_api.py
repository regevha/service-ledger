import base64
import json
from email import policy
from email.parser import BytesParser
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from app import email_poller, models
from app.config import get_settings
from app.services import gmail_api
from tests.test_email_intake import SENDER, message, service_pdf

MAILBOX = "intake@example.org"
ORIGINAL_ID = "<gmail-oauth-test@example.org>"
RAW = b"Authentication-Results: mx.google.com; dmarc=pass header.from=example.com\r\n"


@pytest.fixture()
def gmail_settings(monkeypatch):
    settings = get_settings()
    for name, value in {
        "email_intake_enabled": True,
        "email_mailbox": "gmail",
        "email_sender": "gmail",
        "email_intake_local_no_auth": True,
        "shared_password": "",
        "frontend_dist_dir": "",
        "email_intake_address": MAILBOX,
        "email_trusted_authserv_id": "mx.google.com",
        "email_gmail_oauth": SecretStr(json.dumps({
            "client_id": "synthetic-client", "client_secret": "synthetic-secret",
            "refresh_token": "synthetic-refresh", "mailbox": MAILBOX,
        })),
    }.items():
        monkeypatch.setattr(settings, name, value)
    return settings


@pytest.fixture()
def gmail_ui(client, gmail_settings):
    return TestClient(client.app, base_url="http://127.0.0.1:8084", client=("127.0.0.1", 50000))


def gmail_transport(monkeypatch, handlers):
    original = httpx.Client
    monkeypatch.setattr(gmail_api.httpx, "Client", lambda **options: original(
        transport=httpx.MockTransport(handlers), **options,
    ))


@pytest.mark.parametrize("scheduled", [False, True])
def test_gmail_intake_uses_google_thread_and_trashes_after_commit(gmail_ui, db_session, monkeypatch, scheduled):
    client = gmail_ui
    assert client.post("/email-intake/allowed-senders", json={"value": SENDER, "label": "Test lab"}).status_code == 201
    raw = RAW.replace(b"example.com", SENDER.split("@")[1].encode()) + message(service_pdf(), message_id=ORIGINAL_ID)
    events = []

    def google(request):
        path = request.url.path
        if path == "/token":
            assert parse_qs(request.content.decode())["grant_type"] == ["refresh_token"]
            return httpx.Response(200, json={"access_token": "synthetic-access", "expires_in": 3600})
        assert request.headers["Authorization"] == "Bearer synthetic-access"
        if path.endswith("/profile"):
            return httpx.Response(200, json={"emailAddress": MAILBOX})
        if path.endswith("/messages"):
            assert request.url.params["labelIds"] == "INBOX"
            events.append("list")
            return httpx.Response(200, json={
                "messages": [] if "trash" in events else [{"id": "ab", "threadId": "ac"}],
            })
        if path.endswith("/messages/ab"):
            if request.url.params["format"] == "metadata":
                return httpx.Response(200, json={
                    "internalDate": "1760000000000", "sizeEstimate": len(raw), "labelIds": ["INBOX"],
                })
            assert request.url.params["format"] == "raw"
            return httpx.Response(200, json={"raw": base64.urlsafe_b64encode(raw).decode().rstrip("=")})
        if path.endswith("/messages/ab/trash"):
            row = db_session.scalar(select(models.IntakeMessage))
            assert row is not None and row.reply_thread_id == "ac"
            events.append("trash")
            return httpx.Response(200, json={})
        assert path.endswith("/messages/send")
        payload = json.loads(request.content)
        receipt = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(payload["raw"]))
        assert payload["threadId"] == "ac"
        assert str(receipt["In-Reply-To"]) == ORIGINAL_ID
        assert str(receipt["To"]) == SENDER
        if scheduled and "needs-scope" not in events:
            events.append("needs-scope")
            return httpx.Response(403, json={
                "error": {"details": [{"reason": "ACCESS_TOKEN_SCOPE_INSUFFICIENT"}]},
            })
        events.append("send")
        return httpx.Response(200, json={})

    gmail_transport(monkeypatch, google)
    if scheduled:
        assert email_poller.poll_once(trigger="automatic", scheduled=True) == 1
        db_session.expire_all()
        pending = db_session.scalar(select(models.IntakeMessage))
        assert pending.reply_attempts == 0 and pending.reply_thread_id == "ac"
        status = client.get("/email-intake/status").json()
        assert status["automatic_status"] == "healthy"
        assert status["receipt_check"]["error_code"] == "gmail_reconnect"
        response = client.post("/email-intake/poll", json={})
        assert response.status_code == 200 and response.json()["handled"] == 0
        assert events == ["list", "trash", "needs-scope", "list", "send"]
    else:
        response = client.post("/email-intake/poll", json={})
        assert response.status_code == 200 and response.json()["handled"] == 1
        assert events == ["list", "trash", "send"]
    db_session.expire_all()
    row = db_session.scalar(select(models.IntakeMessage))
    assert row.reply_status == models.IntakeReplyStatus.sent and row.reply_thread_id is None
    assert len(client.get("/reports").json()) == 1


def test_invalid_refresh_token_flags_the_manual_check(gmail_ui, monkeypatch):
    client = gmail_ui
    def invalid(request):
        assert request.url.host == "oauth2.googleapis.com"
        return httpx.Response(400, json={"error": "invalid_grant", "error_description": "test data"})

    gmail_transport(monkeypatch, invalid)
    assert client.post("/email-intake/poll", json={}).status_code == 502
    status = client.get("/email-intake/status").json()
    assert status["mailbox"] == "gmail" and status["manual_check"]["error_code"] == "gmail_reconnect"


def test_unauthorized_api_response_renews_once_and_profile_is_rechecked(gmail_settings, monkeypatch):
    refreshes = []
    profiles = []
    def google(request):
        if request.url.path == "/token":
            refreshes.append(1)
            return httpx.Response(200, json={"access_token": f"token-{len(refreshes)}", "expires_in": 3600})
        if request.url.path.endswith("/profile"):
            profiles.append(request.headers["Authorization"])
            return httpx.Response(200, json={"emailAddress": MAILBOX})
        if request.headers["Authorization"] == "Bearer token-1":
            return httpx.Response(401)
        return httpx.Response(200, json={})

    gmail_transport(monkeypatch, google)
    transport = gmail_api.GmailClient(gmail_settings)
    assert transport.request("GET", "/messages") == {}
    assert transport.request("GET", "/messages") == {}
    assert profiles == ["Bearer token-1", "Bearer token-2"]


def test_refuses_wrong_gmail_profile_before_reading_inbox(gmail_settings, monkeypatch):
    def google(request):
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "synthetic-access", "expires_in": 3600})
        assert request.url.path.endswith("/profile")
        return httpx.Response(200, json={"emailAddress": "other@example.org"})

    gmail_transport(monkeypatch, google)
    with pytest.raises(gmail_api.GmailReconnectRequired):
        gmail_api.GmailClient(gmail_settings).request("GET", "/messages")


def test_oversized_gmail_message_uses_headers_and_guarded_trash(gmail_settings, monkeypatch):
    def google(request):
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "synthetic-access", "expires_in": 3600})
        if request.url.path.endswith("/profile"):
            return httpx.Response(200, json={"emailAddress": MAILBOX})
        if request.url.path.endswith("/messages"):
            return httpx.Response(200, json={"messages": [{"id": "ab", "threadId": "ac"}]})
        if request.url.path.endswith("/trash"):
            return httpx.Response(200, json={})
        assert request.url.params["format"] == "metadata"
        return httpx.Response(200, json={
            "internalDate": "1760000000000", "sizeEstimate": gmail_settings.email_max_message_bytes + 1,
            "labelIds": ["INBOX"], "payload": {"headers": [{"name": "From", "value": SENDER}]},
        })

    gmail_transport(monkeypatch, google)
    with gmail_api.GmailMailbox(gmail_settings) as mailbox:
        with pytest.raises(ValueError, match="not fetched"):
            mailbox.acknowledge("ab")
        item, = mailbox.fetch()
        assert item.raw is None and item.headers == f"From: {SENDER}\r\n\r\n".encode()
        mailbox.acknowledge(item.ref)
        with pytest.raises(ValueError, match="not fetched"):
            mailbox.acknowledge(item.ref)


def test_gmail_configuration_requires_matching_pair_and_mailbox(gmail_settings, monkeypatch):
    assert email_poller.mailbox_setup_error(gmail_settings) is None
    monkeypatch.setattr(gmail_settings, "email_sender", "smtp")
    assert "both" in email_poller.mailbox_setup_error(gmail_settings)
    monkeypatch.setattr(gmail_settings, "email_sender", "gmail")
    monkeypatch.setattr(gmail_settings, "email_intake_address", "wrong@example.org")
    assert "EMAIL_GMAIL_OAUTH" in email_poller.mailbox_setup_error(gmail_settings)
