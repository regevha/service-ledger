"""Record mailbox and receipt health without storing message data."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Literal

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models.intake import IntakeConnectionHealth, IntakePollingSettings

PollTrigger = Literal["manual", "automatic"]
Activity = Literal["manual", "automatic", "receipt"]
logger = logging.getLogger(__name__)


def get_polling_settings(db: Session, default_interval: float) -> tuple[bool, float]:
    row = db.get(IntakePollingSettings, 1)
    return (row.enabled, row.interval_minutes * 60) if row else (True, default_interval)


def save_polling_settings(db: Session, enabled: bool, interval_minutes: int) -> None:
    values = {"enabled": enabled, "interval_minutes": interval_minutes}
    statement = insert(IntakePollingSettings).values(id=1, **values)
    db.execute(statement.on_conflict_do_update(index_elements=[IntakePollingSettings.id], set_=values))
    db.commit()


def automatic_poll_due(db: Session, default_interval: float, *, scheduled: bool) -> bool:
    enabled, interval = get_polling_settings(db, default_interval)
    if not enabled:
        return False
    last = db.get(IntakeConnectionHealth, "automatic")
    if last is None:
        return True
    now = datetime.now(timezone.utc)
    checked_at = last.checked_at
    if scheduled:
        # The production job starts each minute. Start-up jitter within a minute
        # should not skip a whole tick when the chosen interval is one minute.
        now = now.replace(second=0, microsecond=0)
        checked_at = checked_at.replace(second=0, microsecond=0)
    return now - checked_at >= timedelta(seconds=interval)


def record_check(activity: Activity, error_code: str | None = None) -> None:
    checked = datetime.now(timezone.utc)
    statement = insert(IntakeConnectionHealth).values(
        activity=activity, checked_at=checked, succeeded_at=None if error_code else checked, error_code=error_code,
    )
    update = statement.on_conflict_do_update(
        index_elements=[IntakeConnectionHealth.activity],
        set_={
            "checked_at": statement.excluded.checked_at,
            "succeeded_at": func.coalesce(statement.excluded.succeeded_at, IntakeConnectionHealth.succeeded_at),
            "error_code": statement.excluded.error_code,
        },
        where=statement.excluded.checked_at >= IntakeConnectionHealth.checked_at,
    )
    try:
        with SessionLocal.begin() as db:
            db.execute(update)
    except SQLAlchemyError as exc:
        logger.warning("Email intake health could not be saved (%s).", type(exc).__name__)
    if error_code:
        logger.warning("email_intake_check activity=%s result=failed code=%s", activity, error_code)
    else:
        logger.info("email_intake_check activity=%s result=success", activity)
