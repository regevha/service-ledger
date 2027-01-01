"""Pydantic shapes: report photos (part of app/schemas, see __init__.py; docs/features/report-photos/API.md)."""
from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel

__all__ = ["ReportPhotoCaptionIn", "ReportPhotoOut"]


class ReportPhotoOut(BaseModel):
    """One photo on a report. Nothing about where it came from (R-7): no original file name, uploader, device data
    or size of the original. The two URLs are served by the app itself, behind sign-in (AC-26)."""

    id: uuid.UUID
    report_id: uuid.UUID
    # At most 200 characters, already scrubbed (AC-04).
    caption: str | None
    # The stored photo, after the server pipeline.
    width: int
    height: int
    created_at: datetime
    file_url: str
    thumbnail_url: str
    # The server found and blurred a face the browser missed (AC-14). Always false for photos added since the
    # server stopped checking for faces (SL-242); kept for older photos.
    server_blurred: bool


class ReportPhotoCaptionIn(BaseModel):
    """PATCH /reports/{report_id}/photos/{photo_id}. The caption is trimmed and scrubbed by the server; empty or
    null means none. Its length (at most 200 characters after trimming) is checked after the report and photo are
    found, so a missing photo answers 404 first (API.md)."""

    caption: str | None
