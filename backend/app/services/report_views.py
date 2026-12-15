"""How a report is shown in a list (shared by the reports and instrument-models routers)."""
from __future__ import annotations

from app import models, schemas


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
    )

