"""Downtime of an instrument, in working days, from a fault date to a service date.

A repair report can carry the day the fault was first noticed (a date plus morning or afternoon) and
the half of the day the service ended in. Downtime is computed here from those values and is never
stored, so the rule can change (holidays, for example) without a data migration.

The working week is Sunday to Thursday: two half-day slots a day (morning, afternoon). Friday has one
slot (the morning) and Saturday none. The downtime is the number of slots from the start to the end,
both included, times 0.5.
"""
from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta

from app import models

HALVES = ("am", "pm")
DEFAULT_START_HALF = "am"
DEFAULT_END_HALF = "pm"

# date.weekday(): Monday is 0 ... Sunday is 6.
_FULL_DAYS = {6, 0, 1, 2, 3}  # Sunday to Thursday
_FRIDAY = 4


def _slots_of(day: date) -> tuple[str, ...]:
    weekday = day.weekday()
    if weekday in _FULL_DAYS:
        return HALVES
    if weekday == _FRIDAY:
        return ("am",)
    return ()


def half_day_slots(start: date, start_half: str, end: date, end_half: str) -> Iterator[tuple[date, str]]:
    """The working half days from the start to the end, both included, in order. Nothing when the end is
    before the start."""
    first = (start, HALVES.index(start_half))
    last = (end, HALVES.index(end_half))
    day = start
    while day <= end:
        for half in _slots_of(day):
            if first <= (day, HALVES.index(half)) <= last:
                yield day, half
        day += timedelta(days=1)


def working_days(start: date, start_half: str, end: date, end_half: str) -> float:
    return 0.5 * sum(1 for _ in half_day_slots(start, start_half, end, end_half))


def order_problem(start: date | None, start_half: str | None, end: date | None, end_half: str | None) -> str | None:
    """Why this start and end cannot both be right, or None when they can (or when one is missing)."""
    if start is None or end is None:
        return None
    if start > end:
        return "The fault date is after the service date."
    if start == end and (start_half or DEFAULT_START_HALF) == "pm" and (end_half or DEFAULT_END_HALF) == "am":
        return "On the same day the fault cannot be noticed in the afternoon and the service end in the morning."
    return None


def report_downtime(report: models.Report) -> float | None:
    """The report's downtime in working days, or None when it is unknown: not a repair, no fault date,
    no service date, or dates in the wrong order. Unknown is not zero."""
    template = report.applied_template
    if template is None or template.report_type != models.ReportType.repair:
        return None
    start, end = report.fault_noticed_date, report.report_date
    if start is None or end is None:
        return None
    start_half = report.fault_noticed_half or DEFAULT_START_HALF
    end_half = report.service_end_half or DEFAULT_END_HALF
    if order_problem(start, start_half, end, end_half):
        return None
    return working_days(start, start_half, end, end_half)


# A mistyped year (0026 for 2026) would otherwise walk centuries day by day. The monthly chart looks at
# no more than this many days back from the service date; the report's own downtime is not affected.
MAX_CHART_SPAN_DAYS = 3660


def report_slots(report: models.Report) -> set[tuple[date, str]] | None:
    """The working half days of a repair, or None when its downtime is unknown (same rule as
    report_downtime). Long spans are cut to the last MAX_CHART_SPAN_DAYS before the service date."""
    if report_downtime(report) is None:
        return None
    start, end = report.fault_noticed_date, report.report_date
    assert start is not None and end is not None
    start_half = report.fault_noticed_half or DEFAULT_START_HALF
    end_half = report.service_end_half or DEFAULT_END_HALF
    earliest = end - timedelta(days=MAX_CHART_SPAN_DAYS)
    if start < earliest:
        start, start_half = earliest, DEFAULT_START_HALF
    return set(half_day_slots(start, start_half, end, end_half))
