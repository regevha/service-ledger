"""Fleet fault patterns (docs/features/fleet-fault-patterns/API.md): the same fault category or part on
several units of one model within a window, worked out on each request from finalized repair reports
(services/fault_patterns.py). Nothing here is stored."""
from __future__ import annotations

import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel

FaultPatternKind = Literal["fault_category", "part"]


class FaultPatternRepairOut(BaseModel):
    """One repair report in a pattern; the screen links it to its report page."""

    report_id: uuid.UUID
    report_date: date


class FaultPatternUnitOut(BaseModel):
    """An affected instrument and its repairs in the pattern, oldest first."""

    instrument_id: uuid.UUID
    name: str
    serial_number: str
    institution_id: uuid.UUID | None
    institution: str | None
    repairs: list[FaultPatternRepairOut]


class FaultPatternInstitutionOut(BaseModel):
    """Affected units per institution; `institution_id` null is the group "no institution recorded"."""

    institution_id: uuid.UUID | None
    name: str | None
    unit_count: int


class FaultPatternOut(BaseModel):
    """One active pattern of a model. `key` names it for the summary endpoints."""

    key: str
    kind: FaultPatternKind
    fault_category: str | None
    part_name: str | None
    part_number: str | None
    label: str
    unit_count: int
    repair_count: int
    first_date: date
    newest_date: date
    new: bool
    units: list[FaultPatternUnitOut]
    institutions: list[FaultPatternInstitutionOut]


class FaultPatternLeftOutOut(BaseModel):
    """Finalized repairs of the model left out of the patterns, by reason."""

    without_date: int  # all time
    after_today: int
    without_fault_category: int  # of repairs_considered
    without_parts_table: int  # of repairs_considered


class ModelFaultPatternsOut(BaseModel):
    """GET /instrument-models/{model_id}/fault-patterns."""

    min_units: int
    window_days: int
    new_days: int
    today: date
    lookback_from: date
    repairs_considered: int
    left_out: FaultPatternLeftOutOut
    patterns: list[FaultPatternOut]


class HomeFaultPatternItemOut(BaseModel):
    """One row of the Home card; it opens the model's page at its Fault patterns part."""

    model_id: uuid.UUID
    model_name: str
    key: str
    kind: FaultPatternKind
    label: str
    unit_count: int
    repair_count: int
    newest_date: date
    new: bool


class HomeFaultPatternsOut(BaseModel):
    """GET /home/fault-patterns: the first `HOME_LIMIT` active patterns of every model."""

    min_units: int
    window_days: int
    new_days: int
    total: int
    more: int
    items: list[HomeFaultPatternItemOut]


class FaultPatternSummaryPartOut(BaseModel):
    """One parts row of a listed report, as stored; the name scrubbed again."""

    part_name: str | None
    part_number: str | None
    qty: int | float | None


class FaultPatternSummaryRowOut(BaseModel):
    """One listed repair: never a report id, instrument name, person or link (AC-18)."""

    serial_number: str
    report_date: date
    fault_categories: list[str]
    parts: list[FaultPatternSummaryPartOut]
    fault_description: str | None
    root_cause: str | None


class FaultPatternSummaryOut(BaseModel):
    """GET /instrument-models/{model_id}/fault-patterns/summary: the vendor summary of one pattern for one
    institute, exactly what the PDF and CSV hold (AC-16 to AC-20, AC-23). `institution` null is "No
    institute recorded"; units at other institutes are only counted (`units_elsewhere`)."""

    title: str
    model_name: str
    manufacturer: str | None
    pattern_kind: FaultPatternKind
    pattern_label: str
    rule: str
    institution: str | None
    first_date: date
    newest_date: date
    units_listed: int
    repairs_listed: int
    units_elsewhere: int
    made_on: date
    rows: list[FaultPatternSummaryRowOut]
    left_out_note: str
