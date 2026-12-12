"""Worker status for the Admin screen: the warning about an always-on worker that has run too long."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from app.config import get_settings
from app.services.worker_uptime import uptime_hours

router = APIRouter(prefix="/admin", tags=["admin"])


class WorkerStatus(BaseModel):
    # on_demand: the API starts a worker run per job (WORKER_TRIGGER is not "none"); nothing bills while idle.
    # always_on: a worker process polls (WORKER_TRIGGER=none).
    mode: Literal["always_on", "on_demand"]
    # Hours the always-on worker has been up; null in on-demand mode or when no live worker has reported.
    always_on_uptime_hours: float | None
    warn_after_hours: float
    # True only when always_on_uptime_hours is above warn_after_hours.
    warning: bool


@router.get("/worker-status", response_model=WorkerStatus)
def get_worker_status() -> WorkerStatus:
    settings = get_settings()
    if settings.worker_trigger != "none":
        return WorkerStatus(mode="on_demand", always_on_uptime_hours=None, warn_after_hours=settings.always_on_worker_warn_hours, warning=False)
    hours = uptime_hours()
    return WorkerStatus(
        mode="always_on",
        always_on_uptime_hours=None if hours is None else round(hours, 1),
        warn_after_hours=settings.always_on_worker_warn_hours,
        warning=hours is not None and hours > settings.always_on_worker_warn_hours,
    )
