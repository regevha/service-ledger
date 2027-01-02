"""How a report is shown in a list (shared by the reports and instrument-models routers)."""
from __future__ import annotations

import re
from typing import Any

from app import models, schemas

# The summary a list row shows (issue #708, owner's pick of January 2, 2027): which of the report's own fields
# it comes from, in order, by report type. Templates that name these fields differently show no summary.
_SUMMARY_FIELDS = {
    "repair": ("fault_description", "work_performed", "service_description"),
    None: ("work_performed", "service_description", "fault_description"),
}
SUMMARY_LENGTH = 120


def _text(value: Any) -> str:
    """A field's value as one line of text, '' when it is not text (a list, a number, a table)."""
    return re.sub(r"\s+", " ", value).strip() if isinstance(value, str) else ""


def summary(fields: dict | None, report_type: str | None) -> str | None:
    """One line on what the report was: the first of its summary fields that has text, cut at a word."""
    names = _SUMMARY_FIELDS["repair"] if report_type == "repair" else _SUMMARY_FIELDS[None]
    for name in names:
        text = _text((fields or {}).get(name))
        if not text:
            continue
        if len(text) <= SUMMARY_LENGTH:
            return text
        cut = text[: SUMMARY_LENGTH - 1]
        space = cut.rfind(" ")
        return (cut[:space] if space > SUMMARY_LENGTH // 2 else cut).rstrip(" ,;:.-") + "…"
    return None


def lab_manager(r: models.Report) -> str | None:
    """The lab manager a report shows: its instrument's current one (None with no instrument or none set).
    The report's own technician_name column is never read; SL-181 drops it."""
    return r.instrument.lab_manager if r.instrument else None


def list_item(r: models.Report) -> schemas.ReportListItemOut:
    """The denormalized list row for one report (see ReportListItemOut)."""
    template = r.applied_template
    return schemas.ReportListItemOut(
        id=r.id,
        status=r.status,
        instrument_model=r.instrument.model if r.instrument else None,
        instrument_serial_number=r.instrument.serial_number if r.instrument else None,
        report_type=template.report_type if template else None,
        technician_name=lab_manager(r),
        report_date=r.report_date,
        fault_noticed_date=r.fault_noticed_date,
        downtime_working_days=r.downtime_working_days,
        created_at=r.created_at,
        finalized_at=r.finalized_at,
        source_channel=r.source.channel if r.source else models.ReportSourceChannel.web,
        summary=summary(r.extracted_fields, template.report_type if template else None),
    )

