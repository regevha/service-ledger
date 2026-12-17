"""Repeat repair flag (docs/features/repeat-repair-flag/API.md): a later finalized repair on one instrument
that matches an earlier one within the window, worked out on each request (services/repeat_repairs.py).
Nothing here is stored. No field holds a person, vendor, issuer, contract, work order or price (AC-22)."""
from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

RepeatMatchKind = Literal["fault_category", "part"]
RepeatStartFrom = Literal["fault_noticed", "report_date"]
RepeatMissingSide = Literal["earlier", "later", "both"]
RepeatNotCheckedReason = Literal["not_a_finalized_repair", "no_instrument", "without_date", "nothing_to_compare"]


class MatchOut(BaseModel):
    """What the two repairs share: a fault category, or a part as written on the later report."""

    kind: RepeatMatchKind
    fault_category: str | None
    part_name: str | None
    part_number: str | None
    label: str


class RepeatPairOut(BaseModel):
    """One repeat repair on an instrument: the later report (marked "Repeat repair") and its earlier repair."""

    earlier_report_id: uuid.UUID
    earlier_date: date
    later_report_id: uuid.UUID
    later_date: date
    later_start_date: date
    later_start_from: RepeatStartFrom
    days_between: int
    matched: list[MatchOut]


class CouldNotCompareOut(BaseModel):
    """A later repair left unpaired because it, or an earlier repair in the window, had nothing to compare."""

    earlier_report_id: uuid.UUID
    earlier_date: date
    later_report_id: uuid.UUID
    later_date: date
    days_between: int
    missing: RepeatMissingSide


class RepeatNotCheckedOut(BaseModel):
    """Repairs that take part but are not checked: no report date, or no fault category and no parts."""

    without_date: int
    nothing_to_compare: int


class InstrumentRepeatRepairsOut(BaseModel):
    """GET /instruments/{id}/repeat-repairs: the instrument's notice and history marks."""

    window_days: int
    repairs: int
    repairs_checked: int
    not_checked: RepeatNotCheckedOut
    repeats: list[RepeatPairOut]
    could_not_compare: list[CouldNotCompareOut]


class RepeatLinkOut(BaseModel):
    """The other report of a pair, seen from one report's page."""

    report_id: uuid.UUID
    report_date: date
    days_between: int
    matched: list[MatchOut]


class ReportRepeatRepairOut(BaseModel):
    """GET /reports/{id}/repeat-repair: the lines on one report's page."""

    window_days: int
    checked: bool
    not_checked_reason: RepeatNotCheckedReason | None
    repeat_of: RepeatLinkOut | None
    followed_by: list[RepeatLinkOut]


class ModelRepeatUnitOut(BaseModel):
    """One instrument of the model and how many of its repairs are repeat repairs."""

    instrument_id: uuid.UUID
    name: str
    serial_number: str
    repeat_count: int


class ModelRepeatRepairsOut(BaseModel):
    """GET /instrument-models/{id}/repeat-repairs: "r of n repairs came back within <window> days"."""

    window_days: int
    min_repairs: int
    repairs: int
    repairs_checked: int
    repeat_count: int
    enough_data: bool
    share: float | None
    not_checked: RepeatNotCheckedOut
    could_not_compare: int
    units: list[ModelRepeatUnitOut]


class HomeRepeatRepairItemOut(BaseModel):
    """One row of the Home card; it opens the later report."""

    instrument_id: uuid.UUID
    model: str
    serial_number: str
    later_report_id: uuid.UUID
    later_date: date
    later_finalized_at: datetime
    earlier_report_id: uuid.UUID
    earlier_date: date
    days_between: int
    matched: list[MatchOut]


class HomeRepeatRepairsOut(BaseModel):
    """GET /home/repeat-repairs: repeat repairs whose later repair was finalized in the last `days` days."""

    window_days: int
    days: int
    total: int
    more: int
    items: list[HomeRepeatRepairItemOut]
