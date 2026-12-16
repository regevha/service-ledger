"""Fleet fault patterns (docs/features/fleet-fault-patterns/API.md, plan decisions D-3, D-5 to D-9).

A pattern is the same fault category, or the same part, on at least MIN_UNITS different instruments of one
model within WINDOW_DAYS. It is worked out on every request from the finalized repair reports as they are
now (the same repairs as the Reliability section, `model_reliability.finalized_repairs_query`); nothing is
stored, cached or sent to Claude. Only stored, approved field values are read.

The rule, per model and key (a fault category, or a part):
- a repair is an *anchor* when the repairs of that key dated within WINDOW_DAYS before it (its own date
  included) are on at least MIN_UNITS instruments;
- the key has an *active* pattern when an anchor is dated within the last WINDOW_DAYS;
- the pattern runs from the oldest repair in its oldest active anchor's window to the key's newest repair,
  so each key has at most one pattern, which grows rather than repeats, and reaches back at most
  2 x WINDOW_DAYS.
"""
from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy.orm import Session, joinedload

from app import models, schemas
from app.services.domain_errors import NotFoundError
from app.services.model_reliability import fault_categories_of, finalized_repairs_query

MIN_UNITS = 2  # N: different instruments needed for a pattern (AC-01)
WINDOW_DAYS = 90  # D: the window, and how long a pattern stays active (AC-01, AC-05)
NEW_DAYS = 14  # a pattern is "new" while its newest repair is this recent (AC-13)
HOME_LIMIT = 5  # rows on the Home card (AC-12)

INSTITUTION = "institution"
CATEGORY: schemas.FaultPatternKind = "fault_category"
PART: schemas.FaultPatternKind = "part"


def lookback_from(today: date) -> date:
    """The furthest back an active pattern can reach."""
    return today - timedelta(days=2 * WINDOW_DAYS)


def _normalized(value: object) -> str:
    """Whitespace removed, case ignored; '' for nothing."""
    if value is None or isinstance(value, bool):
        return ""
    return "".join(str(value).split()).casefold()


@dataclass
class _Row:
    """One usable row of a report's parts table."""

    name: str  # as written
    number: str | None  # as written; None when blank
    norm_name: str
    norm_number: str


def _part_rows(fields: dict) -> list[_Row] | None:
    """The report's parts rows; None when it has no parts table (missing or not a list). Rows that are not
    objects or have no part name are skipped, as the fleet analytics does."""
    table = fields.get("components_replaced")
    if not isinstance(table, list):
        return None
    rows = []
    for entry in table:
        if not isinstance(entry, dict):
            continue
        name = entry.get("part_name")
        norm_name = _normalized(name)
        if not norm_name:
            continue
        number = entry.get("part_number")
        norm_number = _normalized(number)
        rows.append(_Row(str(name).strip(), str(number).strip() if norm_number else None, norm_name, norm_number))
    return rows


@dataclass
class _Repair:
    report: models.Report
    day: date
    categories: list[str]
    parts: list[_Row]


@dataclass
class _Pattern:
    key: str
    kind: schemas.FaultPatternKind
    fault_category: str | None
    part_name: str | None
    part_number: str | None
    repairs: list[_Repair] = field(default_factory=list)

    @property
    def label(self) -> str:
        if self.kind == CATEGORY:
            return self.fault_category or ""
        return f"{self.part_name} ({self.part_number})" if self.part_number else self.part_name or ""

    @property
    def first_date(self) -> date:
        return self.repairs[0].day

    @property
    def newest_date(self) -> date:
        return self.repairs[-1].day

    @property
    def unit_count(self) -> int:
        return len({r.report.instrument_id for r in self.repairs})

    def is_new(self, today: date) -> bool:
        return (today - self.newest_date).days <= NEW_DAYS

    def sort_key(self) -> tuple:
        return (-self.newest_date.toordinal(), -self.unit_count, 0 if self.kind == CATEGORY else 1, self.label.casefold(), self.label)


def _part_keys(repairs: list[_Repair]) -> dict[tuple[int, int], str]:
    """The key of each parts row, by (repair index, row index). A row with a number keys by its number; a
    row without one joins a numbered key only when its name carries exactly one number among the model's
    rows (D-7), otherwise it keys by its name."""
    numbers_by_name: dict[str, set[str]] = defaultdict(set)
    for repair in repairs:
        for row in repair.parts:
            if row.norm_number:
                numbers_by_name[row.norm_name].add(row.norm_number)
    keys = {}
    for i, repair in enumerate(repairs):
        for j, row in enumerate(repair.parts):
            if row.norm_number:
                keys[(i, j)] = f"part-number:{row.norm_number}"
            elif len(numbers_by_name.get(row.norm_name, ())) == 1:
                keys[(i, j)] = f"part-number:{next(iter(numbers_by_name[row.norm_name]))}"
            else:
                keys[(i, j)] = f"part-name:{row.norm_name}"
    return keys


def _active_span(repairs: list[_Repair], today: date) -> list[_Repair]:
    """The repairs of one key's active pattern (oldest first), or [] when the key has none."""
    for anchor in repairs:
        if (today - anchor.day).days > WINDOW_DAYS:
            continue  # not an active anchor; later repairs may be
        window = [r for r in repairs if 0 <= (anchor.day - r.day).days <= WINDOW_DAYS]
        if len({r.report.instrument_id for r in window}) >= MIN_UNITS:
            start = min(r.day for r in window)
            return [r for r in repairs if r.day >= start]
    return []


def _patterns(repairs: list[_Repair], today: date) -> list[_Pattern]:
    """The active patterns of one model's repairs (already limited to the lookback), in the contract's order."""
    repairs = sorted(repairs, key=lambda r: (r.day, r.report.created_at, str(r.report.id)))
    by_key: dict[str, _Pattern] = {}
    part_keys = _part_keys(repairs)
    for i, repair in enumerate(repairs):
        for category in dict.fromkeys(repair.categories):
            key = f"category:{category}"
            pattern = by_key.setdefault(key, _Pattern(key, CATEGORY, category, None, None))
            pattern.repairs.append(repair)
        for j, row in enumerate(repair.parts):
            key = part_keys[(i, j)]
            pattern = by_key.setdefault(key, _Pattern(key, PART, None, None, None))
            if not pattern.repairs or pattern.repairs[-1] is not repair:  # the same part twice is one repair
                pattern.repairs.append(repair)
            # Name and number as written on the newest row (repairs come oldest first).
            pattern.part_name = row.name
            if key.startswith("part-number:") and row.number is not None:
                pattern.part_number = row.number
    active = []
    for pattern in by_key.values():
        span = _active_span(pattern.repairs, today)
        if span:
            pattern.repairs = span
            active.append(pattern)
    return sorted(active, key=_Pattern.sort_key)


def _repair(report: models.Report) -> _Repair:
    fields = report.extracted_fields or {}
    assert report.report_date is not None
    return _Repair(report, report.report_date, fault_categories_of(fields), _part_rows(fields) or [])


def institution_of(instrument: models.Instrument) -> models.Place | None:
    """The institution on the instrument's place chain (a room, a faculty or the institution itself)."""
    place = instrument.place
    while place is not None and place.kind != INSTITUTION:
        place = place.parent
    return place


def _pattern_out(pattern: _Pattern, today: date) -> schemas.FaultPatternOut:
    by_unit: dict[uuid.UUID | None, list[_Repair]] = defaultdict(list)
    for repair in pattern.repairs:
        by_unit[repair.report.instrument_id].append(repair)
    units = []
    for repairs in by_unit.values():
        instrument = repairs[0].report.instrument
        assert instrument is not None  # the repairs query joins the instrument
        institution = institution_of(instrument)
        units.append(
            schemas.FaultPatternUnitOut(
                instrument_id=instrument.id,
                name=instrument.name,
                serial_number=instrument.serial_number,
                institution_id=institution.id if institution is not None else None,
                institution=institution.name if institution is not None else None,
                repairs=[schemas.FaultPatternRepairOut(report_id=r.report.id, report_date=r.day) for r in repairs],
            )
        )
    units.sort(key=lambda u: (u.name, u.serial_number))
    groups: dict[uuid.UUID | None, list] = {}
    for unit in units:
        groups.setdefault(unit.institution_id, [unit.institution, 0])[1] += 1
    institutions = sorted(
        (schemas.FaultPatternInstitutionOut(institution_id=i, name=name, unit_count=n) for i, (name, n) in groups.items()),
        key=lambda g: (-g.unit_count, g.name is None, g.name or ""),
    )
    return schemas.FaultPatternOut(
        key=pattern.key,
        kind=pattern.kind,
        fault_category=pattern.fault_category,
        part_name=pattern.part_name if pattern.kind == PART else None,
        part_number=pattern.part_number if pattern.kind == PART else None,
        label=pattern.label,
        unit_count=pattern.unit_count,
        repair_count=len(pattern.repairs),
        first_date=pattern.first_date,
        newest_date=pattern.newest_date,
        new=pattern.is_new(today),
        units=units,
        institutions=institutions,
    )


def _considered(db: Session, model_id: uuid.UUID, today: date) -> list[models.Report]:
    """The model's finalized repairs dated in the lookback (lookback_from..today), with their instruments."""
    return (
        finalized_repairs_query(db, model_id)
        .options(joinedload(models.Report.instrument))
        .filter(models.Report.report_date >= lookback_from(today), models.Report.report_date <= today)
        .all()
    )


def active_pattern(db: Session, model_id: uuid.UUID, key: str, today: date) -> _Pattern | None:
    """The model's active pattern with this key (its repairs oldest first, each with its report and
    instrument), or None when no active pattern has it. The caller checks that the model exists. Used by
    the vendor summary (services/fault_pattern_summary.py), so it lists exactly the pattern's repairs."""
    found = _patterns([_repair(r) for r in _considered(db, model_id, today)], today)
    return next((p for p in found if p.key == key), None)


def model_fault_patterns(db: Session, model_id: uuid.UUID, today: date) -> schemas.ModelFaultPatternsOut:
    """The active patterns of one model, with their evidence and the left-out counts (AC-01 to AC-10)."""
    if db.get(models.InstrumentModel, model_id) is None:
        raise NotFoundError("Model not found")
    start = lookback_from(today)
    repairs = finalized_repairs_query(db, model_id)
    without_date = repairs.filter(models.Report.report_date.is_(None)).count()
    after_today = repairs.filter(models.Report.report_date > today).count()
    considered = _considered(db, model_id, today)
    without_category = without_parts = 0
    for report in considered:
        fields = report.extracted_fields or {}
        if not fault_categories_of(fields):
            without_category += 1
        if _part_rows(fields) is None:
            without_parts += 1
    return schemas.ModelFaultPatternsOut(
        min_units=MIN_UNITS,
        window_days=WINDOW_DAYS,
        new_days=NEW_DAYS,
        today=today,
        lookback_from=start,
        repairs_considered=len(considered),
        left_out=schemas.FaultPatternLeftOutOut(
            without_date=without_date,
            after_today=after_today,
            without_fault_category=without_category,
            without_parts_table=without_parts,
        ),
        patterns=[_pattern_out(p, today) for p in _patterns([_repair(r) for r in considered], today)],
    )


def home_fault_patterns(db: Session, today: date) -> schemas.HomeFaultPatternsOut:
    """The active patterns of every model, the first HOME_LIMIT in the same order (AC-12 to AC-14).
    Instruments with no model are skipped."""
    considered = (
        finalized_repairs_query(db)
        .options(joinedload(models.Report.instrument))
        .filter(models.Report.report_date >= lookback_from(today), models.Report.report_date <= today)
        .all()
    )
    by_model: dict[uuid.UUID, list[_Repair]] = defaultdict(list)
    for report in considered:
        if report.instrument is not None and report.instrument.model_id is not None:  # always, by the query
            by_model[report.instrument.model_id].append(_repair(report))
    names = (
        dict(db.query(models.InstrumentModel.id, models.InstrumentModel.name).filter(models.InstrumentModel.id.in_(by_model)).all())
        if by_model
        else {}
    )
    found = [(pattern, model_id) for model_id, repairs in by_model.items() for pattern in _patterns(repairs, today)]
    found.sort(key=lambda pm: (*pm[0].sort_key(), names.get(pm[1], ""), str(pm[1])))
    items = [
        schemas.HomeFaultPatternItemOut(
            model_id=model_id,
            model_name=names.get(model_id, ""),
            key=pattern.key,
            kind=pattern.kind,
            label=pattern.label,
            unit_count=pattern.unit_count,
            repair_count=len(pattern.repairs),
            newest_date=pattern.newest_date,
            new=pattern.is_new(today),
        )
        for pattern, model_id in found[:HOME_LIMIT]
    ]
    return schemas.HomeFaultPatternsOut(
        min_units=MIN_UNITS,
        window_days=WINDOW_DAYS,
        new_days=NEW_DAYS,
        total=len(found),
        more=len(found) - len(items),
        items=items,
    )
