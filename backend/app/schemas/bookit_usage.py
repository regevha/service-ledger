"""Shapes of the BookitLab usage endpoints (docs/features/bookit-usage/API.md): the uploads and matches, and the
usage figures.

Only counts, hours, times, BookitLab instrument names and Asset IDs, and Service Ledger instrument names
and serial numbers appear here: no person, group, budget or remark (AC-03, AC-09)."""
from __future__ import annotations

import uuid
from datetime import date, datetime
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
    "InstrumentUsageMonthOut",
    "InstrumentUsageOut",
    "UsageInstrumentOut",
    "ModelUsageReliabilityOut",
    "ReportBookedHoursOut",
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


# --- Usage figures (AC-06 to AC-08) -------------------------------------------------------------------------------


class InstrumentUsageMonthOut(BaseModel):
    month: str = Field(description="YYYY-MM.")
    hours: float = Field(description="Hours of the reservations that count as use (R-4) starting in this month (D-10).")
    reservations: int = Field(description="Reservations that count as use (R-4) starting in this month.")
    repairs: int = Field(description="Finalized repair reports on this instrument with their report date in this month.")
    downtime_days: float = Field(
        description="Working days of the instrument's repair downtime that fall in this month (half days; a half day "
        "in two overlapping repairs counts once)."
    )


class InstrumentUsageOut(BaseModel):
    instrument_id: uuid.UUID
    asset_id: str | None = Field(description="The instrument's BookitLab Asset ID; null when not matched.")
    has_usage: bool = Field(description="False when the instrument is not matched or has no reservations.")
    covers_from: date | None = Field(description="Date of the earliest start of its reservations (any status).")
    covers_to: date | None = Field(description="Date of the latest end of its reservations (any status).")
    total_hours: float
    months: list[InstrumentUsageMonthOut] = Field(
        description="Every month from covers_from to covers_to, oldest first, zero months included; empty without usage."
    )


class UsageInstrumentOut(BaseModel):
    id: uuid.UUID
    name: str
    serial_number: str


class ModelUsageReliabilityOut(BaseModel):
    model_id: uuid.UUID
    instruments: int = Field(description="Instruments of the model.")
    instruments_with_usage: int
    instruments_without_usage: list[UsageInstrumentOut] = Field(description="By name: the note (AC-07).")
    covers_from: date | None = Field(description="Earliest covered date of the instruments with usage; null when none.")
    covers_to: date | None = Field(description="Latest covered date of the instruments with usage; null when none.")
    hours: float = Field(description="Counted hours (R-4) of the instruments with usage.")
    repairs: int = Field(
        description="Their finalized repairs (Reliability filter) dated inside each instrument's own covered period."
    )
    repairs_per_100_hours: float | None = Field(description="Null when withheld.")
    withheld: Literal["too_few_repairs", "no_usage"] | None = Field(
        description="no_usage: no counted hours; too_few_repairs: fewer than min_repairs repairs; null when shown."
    )
    min_repairs: int


BookedHoursReason = Literal["not_a_repair_or_no_downtime", "no_instrument", "no_usage", "not_covered"]


class ReportBookedHoursOut(BaseModel):
    report_id: uuid.UUID
    known: bool
    reason: BookedHoursReason | None = Field(description="Why the booked hours are not known; null when known.")
    window_from: datetime | None = Field(
        description="Start of the downtime window (fault date 00:00 or 12:00); null when the downtime is unknown."
    )
    window_to: datetime | None = Field(
        description="End of the window, not included (service date 12:00, or the next day's 00:00); null when the "
        "downtime is unknown."
    )
    booked_hours: float | None = Field(description="Counted reservations' hours inside the window (R-4); null when not known.")
    booked_reservations: int | None = Field(description="Counted reservations inside the window; null when not known.")
    not_counted_hours: float | None = Field(
        description="Hours of not-counted reservations (cancelled, rejected, no-show) inside the window; null when not known."
    )
    partly_covered: bool = Field(
        description="True when the window starts before or ends after the instrument's covered period."
    )
