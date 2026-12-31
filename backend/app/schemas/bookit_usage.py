"""Shapes of the BookitLab usage upload endpoints (docs/features/bookit-usage/API.md).

Only counts, hours, times, BookitLab instrument names and Asset IDs, and Service Ledger instrument names
and serial numbers appear here: no person, group, budget or remark (AC-03, AC-09)."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

__all__ = [
    "BookitInvalidRowOut",
    "BookitStatusValueOut",
    "ReservationUploadOut",
    "SuggestionInstrumentOut",
    "InstrumentListSuggestionOut",
    "SuggestionCountsOut",
    "InstrumentListSuggestionsOut",
    "BookitMatchIn",
    "BookitMatchOut",
    "BookitMatchConflictOut",
    "UnmatchedAssetOut",
]

InvalidRowReason = Literal["missing_value", "unreadable_time", "unreadable_duration", "end_before_start"]


class BookitInvalidRowOut(BaseModel):
    row: int = Field(description="The row number in the sheet or file (the heading row counts).")
    reason: InvalidRowReason


class BookitStatusValueOut(BaseModel):
    status: str
    rows: int
    counted: bool = Field(description="False when the status is in BOOKIT_NOT_COUNTED_STATUSES (R-4).")
    new: bool = Field(description="True when no reservation stored before this upload had this status.")


class ReservationUploadOut(BaseModel):
    rows_read: int
    added: int
    updated: int
    skipped: int
    skipped_unchanged: int
    skipped_invalid: int
    invalid_rows: list[BookitInvalidRowOut] = Field(description="At most 50, in sheet order.")
    unmatched_rows: int
    unmatched_assets: int
    covers_from: datetime | None
    covers_to: datetime | None
    status_values: list[BookitStatusValueOut]


class SuggestionInstrumentOut(BaseModel):
    id: uuid.UUID
    name: str
    serial_number: str


class InstrumentListSuggestionOut(BaseModel):
    asset_id: str
    bookit_name: str
    brand_barcode_number: str | None
    state: Literal["suggested", "unmatched", "matched"]
    by: Literal["serial", "name"] | None
    reason: Literal["several", "none"] | None
    instrument: SuggestionInstrumentOut | None


class SuggestionCountsOut(BaseModel):
    suggested: int
    unmatched: int
    matched: int


class InstrumentListSuggestionsOut(BaseModel):
    rows_read: int
    skipped_invalid: int
    items: list[InstrumentListSuggestionOut]
    counts: SuggestionCountsOut


class BookitMatchIn(BaseModel):
    asset_id: str = Field(description="BookitLab's Asset ID; trimmed, 1 to 64 characters.")


class BookitMatchOut(BaseModel):
    instrument_id: uuid.UUID
    name: str
    serial_number: str
    asset_id: str
    reservations: int = Field(description="Reservations with this Asset ID, any status.")
    hours: float = Field(description="Hours of the reservations that count as use (R-4).")


class BookitMatchConflictOut(BaseModel):
    detail: str
    instrument_id: uuid.UUID = Field(description="The instrument that already has this Asset ID.")


class UnmatchedAssetOut(BaseModel):
    asset_id: str
    instrument_name: str
    reservations: int
    hours: float
    first_start: datetime
    last_end: datetime
