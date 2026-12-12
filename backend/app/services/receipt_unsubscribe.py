"""Create and redeem capabilities that can only turn off email receipts."""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import IntakeNotificationOptOut, IntakeUnsubscribeToken

UNSUBSCRIBE_PATH = "/email-unsubscribe"
_LINK_LIFETIME = timedelta(days=90)


def unsubscribe_base(settings: Settings) -> str | None:
    if not settings.email_intake_enabled:
        return None
    base = settings.email_unsubscribe_base_url.strip()
    if not base and settings.local_imap_without_password:
        base = settings.email_report_base_url.strip()
    if not base or "\\" in base or any(character.isspace() for character in base):
        return None
    try:
        url = urlsplit(base)
        if not url.hostname or url.username is not None or url.query or url.fragment or url.path not in ("", "/"):
            return None
        # Reject invalid ports here even when urlsplit itself accepts the authority.
        _ = url.port
        if settings.local_imap_without_password:
            if url.hostname in {"localhost", "127.0.0.1", "::1"} and url.scheme in {"http", "https"}:
                return base.rstrip("/")
            return None
        if url.scheme == "https":
            return base.rstrip("/")
    except ValueError:
        pass
    return None


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def issue_link(db: Session, address: str, settings: Settings) -> str | None:
    base = unsubscribe_base(settings)
    if base is None:
        return None
    token = secrets.token_urlsafe(32)
    db.add(IntakeUnsubscribeToken(
        digest=_digest(token), address=address, expires_at=datetime.now(timezone.utc) + _LINK_LIFETIME,
    ))
    # Fragments stay out of web requests, ingress logs and Referer headers.
    return f"{base}{UNSUBSCRIBE_PATH}#{token}"


def suppress_receipts(db: Session, address: str) -> None:
    db.execute(insert(IntakeNotificationOptOut).values(address=address).on_conflict_do_nothing())


def confirm(db: Session, token: str) -> bool:
    entry = db.get(IntakeUnsubscribeToken, _digest(token))
    if entry is None or entry.expires_at <= datetime.now(timezone.utc):
        return False
    suppress_receipts(db, entry.address)
    db.commit()
    return True


def prune_expired(db: Session) -> None:
    db.execute(delete(IntakeUnsubscribeToken).where(IntakeUnsubscribeToken.expires_at <= datetime.now(timezone.utc)))
