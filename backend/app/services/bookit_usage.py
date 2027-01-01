"""BookitLab usage figures (docs/features/bookit-usage/API.md, AC-06 to AC-08): hours of use per month per
instrument next to its repairs and downtime, repairs per 100 hours of use per model, and the booked hours that
fell inside a repair's downtime.

Worked out from the stored reservations each time; nothing is stored (plan D-4). A reservation counts as use
unless its status is one of the not-counted statuses (R-4), passed in by the caller; its hours are its
`duration_hours`. Times are Israel wall-clock times without a zone (plan D-8), so months, covered dates and
downtime windows need no conversion. Only counts, hours, dates and instrument names and serial numbers come out:
no person, group, budget or remark (AC-09).
"""
from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models, schemas
from app.models import BookitReservation, Instrument
from app.schemas.bookit_usage import BookedHoursReason
from app.services.bookit_import import _counted, _counted_hours, _hours, not_counted_set
from app.services.domain_errors import NotFoundError
from app.services.downtime import downtime_span, report_slots
from app.services.model_reliability import (
    MIN_REPAIRS,
    finalized_repairs_base_query,
    finalized_repairs_query,
)


@dataclass(frozen=True)
class _Covered:
    """One instrument's reservations at a glance: the covered dates (any status) and the counted hours."""

    reservations: int
    covers_from: date
    covers_to: date
    hours: Decimal


def _covered(
    db: Session, instrument_ids: Iterable[uuid.UUID], not_counted_lower: frozenset[str]
) -> dict[uuid.UUID, _Covered]:
    """The covered period and counted hours of each instrument that has reservations. The reservations'
    instrument_id is the copy of the current match (plan D-6), so an unmatched instrument has none."""
    ids = list(instrument_ids)
    if not ids:
        return {}
    rows = db.execute(
        select(
            BookitReservation.instrument_id,
            func.count(BookitReservation.id),
            func.min(BookitReservation.start_at),
            func.max(BookitReservation.end_at),
            _counted_hours(not_counted_lower),
        )
        .where(BookitReservation.instrument_id.in_(ids))
        .group_by(BookitReservation.instrument_id)
    )
    return {
        instrument_id: _Covered(count, first.date(), last.date(), Decimal(hours or 0))
        for instrument_id, count, first, last, hours in rows
    }


def _month_key(day: date) -> tuple[int, int]:
    return day.year, day.month


def _months(first: tuple[int, int], last: tuple[int, int]) -> list[tuple[int, int]]:
    out = []
    year, month = first
    while (year, month) <= last:
        out.append((year, month))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return out


# --- AC-06: hours per month per instrument -----------------------------------------------------------------------


def instrument_usage(db: Session, instrument_id: uuid.UUID, not_counted: Collection[str]) -> schemas.InstrumentUsageOut:
    """AC-06: hours of use per month (each reservation's hours in the month of its start, plan D-10), every month
    from the first covered date to the last, next to the repairs and downtime days of each month."""
    instrument = db.get(Instrument, instrument_id)
    if instrument is None:
        raise NotFoundError("Instrument not found")
    not_counted_lower = not_counted_set(not_counted)
    covered = _covered(db, [instrument.id], not_counted_lower).get(instrument.id) if instrument.bookit_asset_id else None
    if covered is None:
        return schemas.InstrumentUsageOut(
            instrument_id=instrument.id,
            asset_id=instrument.bookit_asset_id,
            has_usage=False,
            covers_from=None,
            covers_to=None,
            total_hours=0.0,
            months=[],
        )

    month = func.date_trunc("month", BookitReservation.start_at).label("month")
    usage = {
        _month_key(start): (count, hours)
        for start, count, hours in db.execute(
            select(
                month,
                func.count(BookitReservation.id).filter(_counted(not_counted_lower)),
                _counted_hours(not_counted_lower),
            )
            .where(BookitReservation.instrument_id == instrument.id)
            .group_by(month)
        )
    }

    repairs_per_month: dict[tuple[int, int], int] = defaultdict(int)
    slots: set[tuple[date, str]] = set()  # a half day in two overlapping repairs counts once
    for report in finalized_repairs_base_query(db).filter(models.Report.instrument_id == instrument.id):
        if report.report_date is not None:
            repairs_per_month[_month_key(report.report_date)] += 1
        slots |= report_slots(report) or set()
    halves_per_month: dict[tuple[int, int], int] = defaultdict(int)
    for day, _half in slots:
        halves_per_month[_month_key(day)] += 1

    months = []
    for year, number in _months(_month_key(covered.covers_from), _month_key(covered.covers_to)):
        count, hours = usage.get((year, number), (0, 0))
        months.append(
            schemas.InstrumentUsageMonthOut(
                month=f"{year:04d}-{number:02d}",
                hours=_hours(hours),
                reservations=count,
                repairs=repairs_per_month.get((year, number), 0),
                downtime_days=0.5 * halves_per_month.get((year, number), 0),
            )
        )
    return schemas.InstrumentUsageOut(
        instrument_id=instrument.id,
        asset_id=instrument.bookit_asset_id,
        has_usage=True,
        covers_from=covered.covers_from,
        covers_to=covered.covers_to,
        total_hours=_hours(covered.hours),
        months=months,
    )


# --- AC-07: repairs per 100 hours per model ---------------------------------------------------------------------


def model_usage_reliability(
    db: Session, model_id: uuid.UUID, not_counted: Collection[str]
) -> schemas.ModelUsageReliabilityOut:
    """AC-07: repairs per 100 hours of use over the period the data covers. Each instrument with usage counts its
    finalized repairs dated inside its own covered period, over its counted hours (plan D-15); withheld with no
    counted hours or below MIN_REPAIRS repairs. The instruments without usage are listed as the note."""
    if db.get(models.InstrumentModel, model_id) is None:
        raise NotFoundError("Model not found")
    not_counted_lower = not_counted_set(not_counted)
    units = db.scalars(
        select(Instrument).where(Instrument.model_id == model_id).order_by(Instrument.name, Instrument.serial_number)
    ).all()
    matched = [unit.id for unit in units if unit.bookit_asset_id]
    covered = _covered(db, matched, not_counted_lower)

    repairs = 0
    for report in finalized_repairs_query(db, model_id).filter(
        models.Report.instrument_id.in_(list(covered)), models.Report.report_date.is_not(None)
    ):
        period = covered.get(report.instrument_id) if report.instrument_id else None
        if period is not None and report.report_date and period.covers_from <= report.report_date <= period.covers_to:
            repairs += 1

    hours = sum((period.hours for period in covered.values()), Decimal(0))
    withheld: Literal["too_few_repairs", "no_usage"] | None = None
    if hours <= 0:
        withheld = "no_usage"
    elif repairs < MIN_REPAIRS:
        withheld = "too_few_repairs"
    return schemas.ModelUsageReliabilityOut(
        model_id=model_id,
        instruments=len(units),
        instruments_with_usage=len(covered),
        instruments_without_usage=[
            schemas.UsageInstrumentOut(id=unit.id, name=unit.name, serial_number=unit.serial_number)
            for unit in units
            if unit.id not in covered
        ],
        covers_from=min((period.covers_from for period in covered.values()), default=None),
        covers_to=max((period.covers_to for period in covered.values()), default=None),
        hours=_hours(hours),
        repairs=repairs,
        repairs_per_100_hours=None if withheld else round(float(Decimal(repairs) / hours * 100), 2),
        withheld=withheld,
        min_repairs=MIN_REPAIRS,
    )


# --- AC-08: booked hours inside a repair's downtime -------------------------------------------------------------


def downtime_window(span: tuple[date, str, date, str]) -> tuple[datetime, datetime]:
    """The downtime span in calendar time (plan D-11): from the fault date at 00:00 (am) or 12:00 (pm) to the
    service date at 12:00 (am) or 24:00 (pm), the end not included."""
    start, start_half, end, end_half = span
    window_from = datetime.combine(start, time(12) if start_half == "pm" else time(0))
    window_to = datetime.combine(end, time(12)) if end_half == "am" else datetime.combine(end + timedelta(days=1), time(0))
    return window_from, window_to


def _share(row: BookitReservation, window_from: datetime, window_to: datetime) -> Decimal | None:
    """The reservation's hours inside the window, in proportion to its overlap; a zero-length reservation counts
    whole when it starts inside the window. None when it does not touch the window."""
    length = row.end_at - row.start_at
    if length <= timedelta(0):
        return row.duration_hours if window_from <= row.start_at < window_to else None
    overlap = min(row.end_at, window_to) - max(row.start_at, window_from)
    if overlap <= timedelta(0):
        return None
    return row.duration_hours * Decimal(overlap.total_seconds()) / Decimal(length.total_seconds())


def report_booked_hours(db: Session, report_id: uuid.UUID, not_counted: Collection[str]) -> schemas.ReportBookedHoursOut:
    """AC-08: booked hours that fell inside the repair's downtime window, for any report; `known` is false, with
    a reason, when they cannot be worked out."""
    report = db.get(models.Report, report_id)
    if report is None:
        raise NotFoundError("Report not found")

    def unknown(reason: BookedHoursReason, window: tuple[datetime, datetime] | None = None) -> schemas.ReportBookedHoursOut:
        return schemas.ReportBookedHoursOut(
            report_id=report_id,
            known=False,
            reason=reason,
            window_from=window[0] if window else None,
            window_to=window[1] if window else None,
            booked_hours=None,
            booked_reservations=None,
            not_counted_hours=None,
            partly_covered=False,
        )

    span = downtime_span(report)
    if span is None:
        return unknown("not_a_repair_or_no_downtime")
    window_from, window_to = window = downtime_window(span)
    instrument = db.get(Instrument, report.instrument_id) if report.instrument_id else None
    if instrument is None:
        return unknown("no_instrument", window)
    not_counted_lower = not_counted_set(not_counted)
    covered = _covered(db, [instrument.id], not_counted_lower).get(instrument.id) if instrument.bookit_asset_id else None
    if covered is None:
        return unknown("no_usage", window)
    # The covered period in calendar time: from covers_from at 00:00 to the end of covers_to.
    covered_from = datetime.combine(covered.covers_from, time(0))
    covered_to = datetime.combine(covered.covers_to + timedelta(days=1), time(0))
    if window_to <= covered_from or window_from >= covered_to:
        return unknown("not_covered", window)

    booked = not_booked = Decimal(0)
    booked_reservations = 0
    for row in db.scalars(
        select(BookitReservation).where(
            BookitReservation.instrument_id == instrument.id,
            BookitReservation.start_at < window_to,
            BookitReservation.end_at >= window_from,
        )
    ):
        share = _share(row, window_from, window_to)
        if share is None:
            continue
        if row.status.lower() in not_counted_lower:  # as bookit_import._counted compares
            not_booked += share
        else:
            booked += share
            booked_reservations += 1
    return schemas.ReportBookedHoursOut(
        report_id=report_id,
        known=True,
        reason=None,
        window_from=window_from,
        window_to=window_to,
        booked_hours=_hours(booked),
        booked_reservations=booked_reservations,
        not_counted_hours=_hours(not_booked),
        partly_covered=window_from < covered_from or window_to > covered_to,
    )
