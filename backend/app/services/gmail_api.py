from __future__ import annotations

import base64
import binascii
import json
import re
import time
from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Any

import httpx
from pydantic import BaseModel, SecretStr

from app.config import Settings
from app.services.mailbox import RawMessage, _headers

GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.modify"
_API = "https://gmail.googleapis.com/gmail/v1/users/me"
_TOKEN_URL = "https://oauth2.googleapis.com/token"
_MESSAGE_FIELDS = "sizeEstimate,internalDate,labelIds,payload(headers)"
_MAX_METADATA_BYTES = 256 * 1024


class GmailReconnectRequired(RuntimeError):
    """The mailbox owner must reauthorize the OAuth connection."""


class GmailResponseTooLarge(RuntimeError):
    """The Gmail response exceeded the configured response limit."""


class GmailCredentials(BaseModel):
    client_id: str
    client_secret: SecretStr
    refresh_token: SecretStr
    mailbox: str

    @classmethod
    def from_settings(cls, settings: Settings) -> GmailCredentials:
        try:
            credential = cls.model_validate_json(settings.email_gmail_oauth.get_secret_value())
        except ValueError:
            raise ValueError("Invalid Gmail credentials.") from None
        if (
            not credential.client_id.strip()
            or not credential.client_secret.get_secret_value().strip()
            or not credential.refresh_token.get_secret_value().strip()
            or credential.mailbox.strip().casefold() != settings.email_intake_address.strip().casefold()
        ):
            raise ValueError("Missing Gmail credentials or mailbox address mismatch.")
        return credential


class GmailClient:
    def __init__(self, settings: Settings):
        self.credentials = GmailCredentials.from_settings(settings)
        self._token = ""
        self._expires_at = 0.0

    def _refresh(self, client: httpx.Client) -> None:
        credentials = self.credentials
        response = client.post(_TOKEN_URL, data={
            "grant_type": "refresh_token",
            "client_id": credentials.client_id,
            "client_secret": credentials.client_secret.get_secret_value(),
            "refresh_token": credentials.refresh_token.get_secret_value(),
        })
        if response.status_code in {400, 401} and response.json().get("error") in {
            "invalid_grant", "invalid_client", "unauthorized_client", "invalid_scope",
        }:
            raise GmailReconnectRequired("Reconnect the Gmail mailbox.")
        response.raise_for_status()
        token = response.json()
        if set(token.get("scope", GMAIL_SCOPE).split()) != {GMAIL_SCOPE}:
            raise GmailReconnectRequired("Reconnect Gmail with the Gmail modify scope.")
        access_token = token["access_token"]
        profile = client.get(f"{_API}/profile", headers={"Authorization": f"Bearer {access_token}"})
        if profile.status_code == 401 or _insufficient_scope(profile):
            raise GmailReconnectRequired("Reconnect the Gmail mailbox.")
        profile.raise_for_status()
        if profile.json()["emailAddress"].casefold() != credentials.mailbox.casefold():
            raise GmailReconnectRequired("Reconnect the intended Gmail mailbox.")
        self._expires_at = time.monotonic() + max(0, int(token["expires_in"]) - 60)
        self._token = access_token

    def request(self, method: str, path: str, *, limit: int = _MAX_METADATA_BYTES, **kwargs: Any) -> dict[str, Any]:
        # Avoid redirecting authorization headers, and withhold provider responses from logs.
        try:
            with httpx.Client(timeout=30, follow_redirects=False) as client:
                for attempt in range(2):
                    if time.monotonic() >= self._expires_at:
                        self._refresh(client)
                    with client.stream(method, f"{_API}{path}", headers={"Authorization": f"Bearer {self._token}"},
                                       **kwargs) as response:
                        if response.status_code == 401:
                            self._expires_at = 0
                            if attempt == 0:
                                continue
                            raise GmailReconnectRequired("Reconnect the Gmail mailbox.")
                        if response.status_code == 403:
                            for block in response.iter_bytes(chunk_size=16384):
                                if _scope_error(block):
                                    raise GmailReconnectRequired("Reconnect Gmail with the Gmail modify scope.")
                                break
                        response.raise_for_status()
                        content = bytearray()
                        for chunk in response.iter_bytes(chunk_size=65536):
                            content.extend(chunk)
                            if len(content) > limit:
                                raise GmailResponseTooLarge("Gmail response exceeded the configured limit.")
                        data = json.loads(content) if content else {}
                        if not isinstance(data, dict):
                            raise ValueError("Unexpected Gmail response.")
                        return data
        except (httpx.HTTPError, KeyError, TypeError, ValueError, AttributeError):
            raise RuntimeError("Gmail API request failed.") from None
        raise AssertionError("Gmail request retry exhausted.")


class GmailMailbox:
    def __init__(self, settings: Settings, max_messages: int = 20):
        self.client = GmailClient(settings)
        self.max_bytes = settings.email_max_message_bytes
        self.max_messages = max_messages
        self._handled: set[str] = set()

    def __enter__(self) -> GmailMailbox:
        self._handled.clear()
        return self

    def __exit__(self, *args: Any) -> None:
        self._handled.clear()

    def fetch(self) -> Iterable[RawMessage]:
        page = self.client.request("GET", "/messages", params={"labelIds": "INBOX", "maxResults": self.max_messages})
        for entry in page.get("messages", [])[:self.max_messages]:
            ref = entry["id"]
            thread_id = entry["threadId"]
            if not re.fullmatch(r"[0-9a-f]{1,64}", ref) or not re.fullmatch(r"[0-9a-f]{1,64}", thread_id):
                raise RuntimeError("Invalid Gmail message identifier.")
            path = f"/messages/{ref}"
            metadata = self.client.request("GET", path, params={"format": "metadata", "fields": _MESSAGE_FIELDS})
            if "INBOX" not in metadata.get("labelIds", []):
                continue
            received = datetime.fromtimestamp(int(metadata["internalDate"]) / 1000, timezone.utc)
            raw = self._raw_message(path) if int(metadata["sizeEstimate"]) <= self.max_bytes else None
            headers = None if raw is not None else _metadata_headers(metadata)
            self._handled.add(ref)
            yield RawMessage(ref, raw, received, headers, thread_id)

    def _raw_message(self, path: str) -> bytes | None:
        limit = 4 * ((self.max_bytes + 2) // 3) + 4096
        try:
            result = self.client.request("GET", path, limit=limit, params={"format": "raw", "fields": "raw"})
        except GmailResponseTooLarge:
            return None
        encoded = result["raw"]
        try:
            raw = base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True)
        except (binascii.Error, ValueError):
            raise RuntimeError("Invalid Gmail message encoding.") from None
        return raw if len(raw) <= self.max_bytes else None

    def acknowledge(self, ref: str) -> None:
        if ref not in self._handled:
            raise ValueError("Message was not fetched by this mailbox.")
        self.client.request("POST", f"/messages/{ref}/trash", params={"fields": "id"})
        self._handled.remove(ref)


def _insufficient_scope(response: httpx.Response) -> bool:
    return response.status_code == 403 and _scope_error(response.content)


def _scope_error(content: bytes) -> bool:
    try:
        error = json.loads(content)["error"]
        return any(item.get("reason") == "insufficientPermissions" for item in error.get("errors", [])) or any(
            item.get("reason") == "ACCESS_TOKEN_SCOPE_INSUFFICIENT" for item in error.get("details", [])
        )
    except (KeyError, ValueError, TypeError, AttributeError):
        return False


def _metadata_headers(metadata: dict[str, Any]) -> bytes | None:
    # Preserve Gmail's header order and folding. A fabricated line cannot stand in for a trusted header.
    lines = []
    for item in metadata.get("payload", {}).get("headers", []):
        name, value = item["name"], item["value"]
        value = re.sub(r"\r?\n[ \t]+", " ", value)
        if not re.fullmatch(r"[A-Za-z0-9-]+", name) or "\r" in value or "\n" in value:
            return None
        lines.append(f"{name}: {value}")
    return _headers(("\r\n".join(lines) + "\r\n\r\n").encode())
