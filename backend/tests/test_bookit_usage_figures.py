"""BookitLab usage figures (SL-238, AC-06 to AC-08, plan D-10, D-11, D-15, R-4): hours per month per instrument,
repairs per 100 hours per model and booked hours inside a repair's downtime, worked out by
services/bookit_usage.py. Invented data only (`TST-` serials and asset IDs, "Invented ..." names), fixed dates.

The shared builders at the top are used by test_bookit_usage_figures_api.py too."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from app import models
from app.models import DEFAULT_INSTRUMENT_TYPE_KEY, BookitReservation, Instrument
from app.services import bookit_usage as usage
from app.services.domain_errors import NotFoundError
from app.services.model_reliability import MIN_REPAIRS
from app.services.templates import resolve_template

# The default of BOOKIT_NOT_COUNTED_STATUSES, as the router passes it.
NOT_COUNTED = ("Cancelled", "Canceled", "Rejected", "No Show", "No-Show", "NoShow")
MODEL = "Invented Figures Model"

_ids = iter(range(1, 100_000))


def add_unit(db: Session, serial: str, asset_id: str | None = None, model: str = MODEL, name: str | None = None) -> Instrument:
    unit = Instrument(name=name or f"Invented Unit {serial}", instrument_type=DEFAULT_INSTRUMENT_TYPE_KEY, model=model,
                      manufacturer="Invented Maker", serial_number=serial, bookit_asset_id=asset_id)
    db.add(unit)
    db.commit()
    db.refresh(unit)
    return unit


def add_booking(db: Session, unit: Instrument | None, start: datetime, end: datetime | None = None,
                hours: str | float = 1, status: str = "Completed", asset_id: str | None = None) -> BookitReservation:
    """One stored reservation; `end` defaults to `start` plus `hours`. Its instrument_id follows the unit's match."""
    end = end if end is not None else start + timedelta(hours=float(hours))
    row = BookitReservation(
        bookit_id=f"TST-B{next(_ids):05d}",
        asset_id=asset_id or (unit.bookit_asset_id if unit is not None and unit.bookit_asset_id else "TST-A999"),
        instrument_id=unit.id if unit is not None and unit.bookit_asset_id else None,
        instrument_name="Invented Booked Unit",
        start_at=start,
        end_at=end,
        status=status,
        duration_hours=Decimal(str(hours)),
        last_modified_at=start - timedelta(days=1),
    )
    db.add(row)
    db.commit()
    return row


def template_id(db: Session, report_type: str = "repair") -> uuid.UUID:
    """The seeded generic template of that type (the `seeded` fixture runs seed_templates)."""
    template = resolve_template(db, instrument_type=DEFAULT_INSTRUMENT_TYPE_KEY, report_type=report_type, model=MODEL)
    assert template is not None
    return template.id


def add_report(db: Session, unit: Instrument | None, service: date | None, fault: date | None = None,
               fault_half: str | None = None, end_half: str | None = None, report_type: str = "repair",
               status: models.ReportStatus = models.ReportStatus.finalized) -> models.Report:
    report = models.Report(
        instrument_id=unit.id if unit is not None else None,
        template_id=template_id(db, report_type),
        status=status,
        report_date=service,
        fault_noticed_date=fault,
        fault_noticed_half=fault_half,
        service_end_half=end_half,
        extracted_fields={"fault_description": "Invented fault"},
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return report


def at(day: str, hour: int = 0, minute: int = 0) -> datetime:
    return datetime.combine(date.fromisoformat(day), datetime.min.time()).replace(hour=hour, minute=minute)


# --- AC-06: hours per month per instrument -----------------------------------------------------------------------


def test_an_unmatched_instrument_has_no_usage(seeded):
    db = seeded
    unit = add_unit(db, "TST-F001")
    add_booking(db, None, at("2026-01-05", 9), asset_id="TST-FA9")  # an unmatched asset's reservation
    out = usage.instrument_usage(db, unit.id, NOT_COUNTED)
    assert (out.asset_id, out.has_usage, out.covers_from, out.covers_to, out.total_hours, out.months) == (
        None, False, None, None, 0.0, []
    )


def test_a_matched_instrument_without_reservations_has_no_usage(seeded):
    db = seeded
    unit = add_unit(db, "TST-F002", "TST-FA2")
    out = usage.instrument_usage(db, unit.id, NOT_COUNTED)
    assert out.asset_id == "TST-FA2" and out.has_usage is False and out.months == []


def test_hours_per_month_by_start_month_with_zero_months_repairs_and_downtime(seeded):
    db = seeded
    unit = add_unit(db, "TST-F003", "TST-FA3")
    other = add_unit(db, "TST-F004", "TST-FA4")
    # Crosses into February but goes wholly to January, the month it starts in (D-10).
    add_booking(db, unit, at("2026-01-30", 22), at("2026-02-01", 2), hours="4")
    add_booking(db, unit, at("2026-01-05", 9), hours="2.5", status="Approved")
    add_booking(db, unit, at("2026-01-06", 9), hours="3", status="Cancelled")  # not counted
    add_booking(db, unit, at("2026-03-10", 9), hours="1", status="no show")  # not counted, any case
    add_booking(db, unit, at("2026-04-02", 8), at("2026-04-02", 18), hours="10")
    add_booking(db, other, at("2026-02-10", 9), hours="7")  # another instrument
    # Repairs: Mon 2 to Wed 4 March (3 days), Tue 3 March inside it (counts once), Tue 31 March pm to Wed 1 April
    # am (half a day in each month), one in February without a fault date (no downtime).
    add_report(db, unit, date(2026, 3, 4), fault=date(2026, 3, 2))
    add_report(db, unit, date(2026, 3, 3), fault=date(2026, 3, 3))
    add_report(db, unit, date(2026, 4, 1), fault=date(2026, 3, 31), fault_half="pm", end_half="am")
    add_report(db, unit, date(2026, 2, 16))
    # Not counted: a draft repair, a preventive maintenance, a repair outside the covered months, another unit's.
    add_report(db, unit, date(2026, 3, 18), fault=date(2026, 3, 15), status=models.ReportStatus.draft)
    add_report(db, unit, date(2026, 3, 19), report_type="preventive_maintenance")
    add_report(db, unit, date(2026, 6, 1), fault=date(2026, 5, 31))
    add_report(db, other, date(2026, 3, 25), fault=date(2026, 3, 22))

    out = usage.instrument_usage(db, unit.id, NOT_COUNTED)
    assert out.has_usage is True and out.asset_id == "TST-FA3"
    assert (out.covers_from, out.covers_to) == (date(2026, 1, 5), date(2026, 4, 2))
    assert out.total_hours == 16.5
    assert [m.model_dump() for m in out.months] == [
        {"month": "2026-01", "hours": 6.5, "reservations": 2, "repairs": 0, "downtime_days": 0.0},
        {"month": "2026-02", "hours": 0.0, "reservations": 0, "repairs": 1, "downtime_days": 0.0},
        {"month": "2026-03", "hours": 0.0, "reservations": 0, "repairs": 2, "downtime_days": 3.5},
        {"month": "2026-04", "hours": 10.0, "reservations": 1, "repairs": 1, "downtime_days": 0.5},
    ]


def test_the_covered_range_counts_every_status_and_crosses_a_year(seeded):
    db = seeded
    unit = add_unit(db, "TST-F005", "TST-FA5")
    add_booking(db, unit, at("2025-12-31", 20), at("2026-01-01", 1), hours="5")
    add_booking(db, unit, at("2026-02-03", 9), at("2026-02-03", 10), hours="1", status="Rejected")
    out = usage.instrument_usage(db, unit.id, NOT_COUNTED)
    assert (out.covers_from, out.covers_to) == (date(2025, 12, 31), date(2026, 2, 3))
    assert [(m.month, m.hours, m.reservations) for m in out.months] == [
        ("2025-12", 5.0, 1), ("2026-01", 0.0, 0), ("2026-02", 0.0, 0)
    ]


def test_the_not_counted_statuses_come_from_the_argument(seeded):
    db = seeded
    unit = add_unit(db, "TST-F006", "TST-FA6")
    add_booking(db, unit, at("2026-05-04", 9), hours="2", status="Cancelled")
    add_booking(db, unit, at("2026-05-05", 9), hours="3", status="Invented Hold")
    out = usage.instrument_usage(db, unit.id, [" invented hold "])
    assert out.total_hours == 2.0 and out.months[0].reservations == 1


def test_unknown_instrument_is_not_found(seeded):
    with pytest.raises(NotFoundError):
        usage.instrument_usage(seeded, uuid.uuid4(), NOT_COUNTED)


# --- AC-07: repairs per 100 hours per model ---------------------------------------------------------------------


def _model_id(db: Session, unit: Instrument) -> uuid.UUID:
    db.refresh(unit)
    assert unit.model_id is not None
    return unit.model_id


def test_repairs_per_100_hours_over_each_instruments_own_period(seeded):
    db = seeded
    a = add_unit(db, "TST-M001", "TST-MA1", name="Invented Unit A")
    b = add_unit(db, "TST-M002", "TST-MA2", name="Invented Unit B")
    c = add_unit(db, "TST-M003", name="Invented Unit D")  # not matched
    d = add_unit(db, "TST-M004", "TST-MA4", name="Invented Unit C")  # matched, no reservations
    add_unit(db, "TST-M099", "TST-MA9", model="Invented Other Model")
    # A covers 10 January to 20 June (50 counted hours); B covers 1 to 31 March (150 counted, 20 cancelled).
    add_booking(db, a, at("2026-01-10", 8), at("2026-01-10", 18), hours="10")
    add_booking(db, a, at("2026-06-20", 8), at("2026-06-20", 9), hours="40")
    add_booking(db, b, at("2026-03-01", 9), at("2026-03-31", 15), hours="150")
    add_booking(db, b, at("2026-03-10", 9), hours="20", status="Cancelled")
    # Inside the period of their own instrument: A on both edge days, B mid-March.
    add_report(db, a, date(2026, 1, 10))
    add_report(db, a, date(2026, 6, 20))
    add_report(db, b, date(2026, 3, 15))
    # Outside: before or after the instrument's own period (B's repair is inside A's period, not B's), the
    # instruments without usage, a draft, an undated repair.
    add_report(db, a, date(2026, 1, 9))
    add_report(db, a, date(2026, 7, 1))
    add_report(db, b, date(2026, 4, 1))
    add_report(db, c, date(2026, 3, 10))
    add_report(db, d, date(2026, 3, 10))
    add_report(db, a, date(2026, 2, 2), status=models.ReportStatus.draft)
    add_report(db, a, None)

    out = usage.model_usage_reliability(db, _model_id(db, a), NOT_COUNTED)
    assert (out.instruments, out.instruments_with_usage) == (4, 2)
    assert [u.serial_number for u in out.instruments_without_usage] == ["TST-M004", "TST-M003"]  # by name
    assert (out.covers_from, out.covers_to) == (date(2026, 1, 10), date(2026, 6, 20))
    assert (out.hours, out.repairs, out.repairs_per_100_hours, out.withheld, out.min_repairs) == (
        200.0, 3, 1.5, None, MIN_REPAIRS
    )


def test_below_the_minimum_repairs_the_figure_is_withheld(seeded):
    db = seeded
    a = add_unit(db, "TST-M011", "TST-MA11")
    add_booking(db, a, at("2026-01-10", 8), at("2026-03-10", 8), hours="80")
    add_report(db, a, date(2026, 2, 1))
    add_report(db, a, date(2026, 2, 15))
    out = usage.model_usage_reliability(db, _model_id(db, a), NOT_COUNTED)
    assert (out.hours, out.repairs, out.repairs_per_100_hours, out.withheld) == (80.0, 2, None, "too_few_repairs")


def test_rounding_to_two_places(seeded):
    db = seeded
    a = add_unit(db, "TST-M021", "TST-MA21")
    add_booking(db, a, at("2026-01-10", 8), at("2026-03-10", 8), hours="7")
    for day in (1, 2, 3):
        add_report(db, a, date(2026, 2, day))
    out = usage.model_usage_reliability(db, _model_id(db, a), NOT_COUNTED)
    assert out.repairs_per_100_hours == 42.86 and out.withheld is None


def test_no_instrument_with_usage_is_withheld_as_no_usage(seeded):
    db = seeded
    a = add_unit(db, "TST-M031")
    for day in (1, 2, 3):
        add_report(db, a, date(2026, 2, day))
    out = usage.model_usage_reliability(db, _model_id(db, a), NOT_COUNTED)
    assert (out.instruments, out.instruments_with_usage, out.covers_from, out.covers_to) == (1, 0, None, None)
    assert (out.hours, out.repairs, out.repairs_per_100_hours, out.withheld) == (0.0, 0, None, "no_usage")
    assert [u.serial_number for u in out.instruments_without_usage] == ["TST-M031"]


def test_only_not_counted_reservations_give_no_hours(seeded):
    db = seeded
    a = add_unit(db, "TST-M041", "TST-MA41")
    add_booking(db, a, at("2026-01-10", 8), at("2026-03-10", 8), hours="9", status="Cancelled")
    for day in (1, 2, 3):
        add_report(db, a, date(2026, 2, day))
    out = usage.model_usage_reliability(db, _model_id(db, a), NOT_COUNTED)
    # The instrument has reservations, so it has usage data, but no counted hours: withheld, no division by zero.
    assert (out.instruments_with_usage, out.hours, out.repairs, out.withheld) == (1, 0.0, 3, "no_usage")
    assert out.repairs_per_100_hours is None


def test_unknown_model_is_not_found(seeded):
    with pytest.raises(NotFoundError):
        usage.model_usage_reliability(seeded, uuid.uuid4(), NOT_COUNTED)


# --- AC-08: booked hours inside a repair's downtime -------------------------------------------------------------


@pytest.mark.parametrize(
    "span, expected",
    [
        ((date(2026, 3, 2), "am", date(2026, 3, 4), "pm"), (at("2026-03-02"), at("2026-03-05"))),
        ((date(2026, 3, 2), "pm", date(2026, 3, 4), "am"), (at("2026-03-02", 12), at("2026-03-04", 12))),
        ((date(2026, 3, 2), "am", date(2026, 3, 2), "am"), (at("2026-03-02"), at("2026-03-02", 12))),
        # Calendar time, not working days: across a weekend and a month end.
        ((date(2026, 3, 31), "pm", date(2026, 4, 4), "pm"), (at("2026-03-31", 12), at("2026-04-05"))),
    ],
)
def test_the_downtime_window(span, expected):
    assert usage.downtime_window(span) == expected


def test_booked_hours_in_proportion_to_the_overlap(seeded):
    db = seeded
    unit = add_unit(db, "TST-W001", "TST-WA1")
    other = add_unit(db, "TST-W002", "TST-WA2")
    # Window: Mon 2 March 12:00 to Wed 4 March 12:00.
    report = add_report(db, unit, date(2026, 3, 4), fault=date(2026, 3, 2), fault_half="pm", end_half="am")
    add_booking(db, unit, at("2026-03-01", 9), at("2026-03-02", 12), hours="5")  # ends at the window start
    add_booking(db, unit, at("2026-03-02", 8), at("2026-03-02", 16), hours="8")  # 4 of 8 hours inside: 4
    add_booking(db, unit, at("2026-03-03", 9), at("2026-03-03", 11), hours="2")  # wholly inside: 2
    add_booking(db, unit, at("2026-03-04", 10), at("2026-03-04", 14), hours="3")  # 2 of 4 hours of 3: 1.5
    add_booking(db, unit, at("2026-03-03", 15), at("2026-03-03", 15), hours="0.5")  # zero length inside: whole
    add_booking(db, unit, at("2026-03-02", 12), at("2026-03-02", 12), hours="0.25", status="Approved")  # at start
    add_booking(db, unit, at("2026-03-04", 12), at("2026-03-04", 12), hours="1")  # zero length at the end: out
    add_booking(db, unit, at("2026-03-04", 12), at("2026-03-04", 13), hours="1")  # starts at the end: out
    add_booking(db, unit, at("2026-03-03", 13), at("2026-03-03", 14), hours="1", status="Cancelled")
    add_booking(db, unit, at("2026-03-03", 6), at("2026-03-03", 8), hours="2", status="No Show")
    add_booking(db, other, at("2026-03-03", 9), hours="6")  # another instrument
    out = usage.report_booked_hours(db, report.id, NOT_COUNTED)
    assert (out.known, out.reason) == (True, None)
    assert (out.window_from, out.window_to) == (at("2026-03-02", 12), at("2026-03-04", 12))
    assert (out.booked_hours, out.booked_reservations, out.not_counted_hours, out.partly_covered) == (
        8.25, 5, 3.0, False
    )


def test_default_halves_give_a_whole_day_window_and_any_report_status_works(seeded):
    db = seeded
    unit = add_unit(db, "TST-W011", "TST-WA11")
    report = add_report(db, unit, date(2026, 3, 3), fault=date(2026, 3, 3), status=models.ReportStatus.draft)
    add_booking(db, unit, at("2026-03-02", 22), at("2026-03-03", 2), hours="4")  # 2 of 4 hours inside
    add_booking(db, unit, at("2026-03-03", 23), at("2026-03-04", 1), hours="2")  # 1 of 2 hours inside
    out = usage.report_booked_hours(db, report.id, NOT_COUNTED)
    assert (out.window_from, out.window_to) == (at("2026-03-03"), at("2026-03-04"))
    assert (out.known, out.booked_hours, out.booked_reservations, out.not_counted_hours) == (True, 3.0, 2, 0.0)
    assert out.partly_covered is False


def test_a_window_reaching_past_the_covered_period_is_partly_covered(seeded):
    db = seeded
    unit = add_unit(db, "TST-W021", "TST-WA21")
    report = add_report(db, unit, date(2026, 3, 4), fault=date(2026, 3, 2))
    add_booking(db, unit, at("2026-03-03", 9), at("2026-03-03", 11), hours="2")  # covers 3 March only
    out = usage.report_booked_hours(db, report.id, NOT_COUNTED)
    assert (out.known, out.booked_hours, out.partly_covered) == (True, 2.0, True)


@pytest.mark.parametrize(
    "start, end",
    [
        (at("2026-03-05", 9), at("2026-03-05", 10)),  # the covered period starts the day after the window ends
        (at("2026-02-20", 9), at("2026-03-01", 10)),  # ends the day before the window starts
    ],
)
def test_a_window_wholly_outside_the_covered_period_is_not_covered(seeded, start, end):
    db = seeded
    unit = add_unit(db, "TST-W031", "TST-WA31")
    report = add_report(db, unit, date(2026, 3, 4), fault=date(2026, 3, 2))  # window 2 March to 5 March 00:00
    add_booking(db, unit, start, end, hours="1")
    out = usage.report_booked_hours(db, report.id, NOT_COUNTED)
    assert (out.known, out.reason, out.booked_hours, out.booked_reservations, out.not_counted_hours) == (
        False, "not_covered", None, None, None
    )
    assert (out.window_from, out.window_to) == (at("2026-03-02"), at("2026-03-05"))


def test_no_usage_when_not_matched_or_without_reservations(seeded):
    db = seeded
    matched = add_unit(db, "TST-W041", "TST-WA41")
    unmatched = add_unit(db, "TST-W042")
    add_booking(db, None, at("2026-03-03", 9), asset_id="TST-WA42")  # an unmatched asset in the window
    for unit in (matched, unmatched):
        report = add_report(db, unit, date(2026, 3, 4), fault=date(2026, 3, 2))
        out = usage.report_booked_hours(db, report.id, NOT_COUNTED)
        assert (out.known, out.reason, out.window_from) == (False, "no_usage", at("2026-03-02"))


def test_no_instrument(seeded):
    db = seeded
    report = add_report(db, None, date(2026, 3, 4), fault=date(2026, 3, 2))
    out = usage.report_booked_hours(db, report.id, NOT_COUNTED)
    assert (out.known, out.reason, out.window_from, out.window_to) == (
        False, "no_instrument", at("2026-03-02"), at("2026-03-05")
    )


@pytest.mark.parametrize(
    "service, fault, report_type",
    [
        (date(2026, 3, 4), None, "repair"),  # no fault date
        (None, date(2026, 3, 2), "repair"),  # no service date
        (date(2026, 3, 4), date(2026, 3, 6), "repair"),  # dates in the wrong order
        (date(2026, 3, 4), date(2026, 3, 2), "preventive_maintenance"),  # not a repair
    ],
)
def test_not_a_repair_or_no_downtime(seeded, service, fault, report_type):
    db = seeded
    unit = add_unit(db, "TST-W051", "TST-WA51")
    add_booking(db, unit, at("2026-03-03", 9), hours="2")
    report = add_report(db, unit, service, fault=fault, report_type=report_type)
    out = usage.report_booked_hours(db, report.id, NOT_COUNTED)
    assert (out.known, out.reason, out.window_from, out.window_to, out.booked_hours, out.partly_covered) == (
        False, "not_a_repair_or_no_downtime", None, None, None, False
    )


def test_unknown_report_is_not_found(seeded):
    with pytest.raises(NotFoundError):
        usage.report_booked_hours(seeded, uuid.uuid4(), NOT_COUNTED)
