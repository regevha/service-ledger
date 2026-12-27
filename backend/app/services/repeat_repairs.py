"""Repeat repair flag (docs/features/repeat-repair-flag/API.md, plan decisions D-4 to D-10).

A repeat repair is a later finalized repair on one instrument that matches an earlier finalized repair on
the same instrument (the same fault category, or the same part replaced) and starts at most `window_days`
after it. Worked out on every request from the finalized repair reports as they are now; nothing is
stored, cached, queued or sent to Claude (R-6, AC-08, AC-24).

The rules, per instrument (API.md, "Rules the engine follows"):
- taking part: finalized reports whose template snapshot says `repair` (model_reliability's base query,
  so an instrument with no model is checked too); every other report is left out and not counted;
- not checked: no report date (`without_date`), or no fault category and no usable parts row
  (`nothing_to_compare`); never part of a pair;
- a later repair's start is its fault noticed date when set and not after its report date, else its
  report date; an earlier repair E is a candidate for a later repair L when E's date is strictly before
  L's date, on or before L's start, and L's start is at most the window after it;
- each checked L pairs at most once, with the nearest matching checked candidate (latest date, then later
  created_at, then larger id); an unpaired dated L with candidates is listed once as "could not compare"
  when L, or one of its candidates, has nothing to compare.

Every builder takes `window_days` (the setting) and `today`, so tests can fix both. Only the Home builder
uses `today` (its 30-day period); the others take it so the four read the same.
"""
from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy.orm import Query, Session, joinedload

from app import models, schemas
from app.services.domain_errors import NotFoundError
from app.services.fault_patterns import _Row, part_rows
from app.services.home_summary import _start_of
from app.services.model_reliability import (
    MIN_REPAIRS,
    fault_categories_of,
    finalized_repairs_base_query,
)

HOME_DAYS = 30  # Home lists repeats whose later repair was finalized this recently (AC-13, R-9)
HOME_LIMIT = 6  # rows on the Home card (AC-13)

FAULT_NOTICED: schemas.RepeatStartFrom = "fault_noticed"
REPORT_DATE: schemas.RepeatStartFrom = "report_date"


@dataclass
class Repair:
    """One taking-part repair, read once."""

    report: models.Report
    day: date | None  # the service date (report_date)
    start: date | None  # fault noticed date when set and not after `day`, else `day`
    start_from: schemas.RepeatStartFrom
    categories: list[str]
    parts: list[_Row]

    @property
    def comparable(self) -> bool:
        """It has a fault category or a usable parts row."""
        return bool(self.categories or self.parts)

    @property
    def checked(self) -> bool:
        return self.day is not None and self.comparable

    def order_key(self) -> tuple:
        """Older first; ties by created_at, then id (the nearest candidate is the largest)."""
        assert self.day is not None
        return (self.day, self.report.created_at, self.report.id)


@dataclass
class Pair:
    earlier: Repair
    later: Repair
    matched: list[schemas.MatchOut]

    @property
    def days_between(self) -> int:
        assert self.earlier.day is not None and self.later.day is not None
        return (self.later.day - self.earlier.day).days


@dataclass
class CouldNotCompare:
    earlier: Repair
    later: Repair
    missing: schemas.RepeatMissingSide

    @property
    def days_between(self) -> int:
        assert self.earlier.day is not None and self.later.day is not None
        return (self.later.day - self.earlier.day).days


@dataclass
class Result:
    """The engine's answer for a set of repairs (one instrument, or several taken one instrument at a time)."""

    repairs: list[Repair] = field(default_factory=list)
    pairs: list[Pair] = field(default_factory=list)
    could_not_compare: list[CouldNotCompare] = field(default_factory=list)

    @property
    def without_date(self) -> int:
        return sum(1 for r in self.repairs if r.day is None)

    @property
    def nothing_to_compare(self) -> int:
        return sum(1 for r in self.repairs if r.day is not None and not r.comparable)

    @property
    def checked(self) -> int:
        return sum(1 for r in self.repairs if r.checked)


def read_repair(report: models.Report) -> Repair:
    """A taking-part report as the engine reads it."""
    fields = report.extracted_fields or {}
    day = report.report_date
    noticed = report.fault_noticed_date
    start: date | None = day
    start_from = REPORT_DATE
    if day is not None and noticed is not None and noticed <= day:
        start, start_from = noticed, FAULT_NOTICED
    return Repair(report, day, start, start_from, fault_categories_of(fields), part_rows(fields) or [])


def _part_key(row: _Row) -> str:
    return f"number:{row.norm_number}" if row.norm_number else f"name:{row.norm_name}"


def _same_part(a: _Row, b: _Row) -> bool:
    """R-3: the same number when both have one, otherwise the same name (case and spacing ignored)."""
    if a.norm_number and b.norm_number:
        return a.norm_number == b.norm_number
    return a.norm_name == b.norm_name


def match(later: Repair, earlier: Repair) -> list[schemas.MatchOut]:
    """What the two share: fault categories in the later report's order, then parts in the later report's row
    order, each once, as written on the later report. Empty when they do not match."""
    out: list[schemas.MatchOut] = []
    for category in dict.fromkeys(later.categories):
        if category in earlier.categories:
            out.append(schemas.MatchOut(kind="fault_category", fault_category=category, part_name=None, part_number=None, label=category))
    seen: set[str] = set()
    for row in later.parts:
        key = _part_key(row)
        if key in seen or not any(_same_part(row, other) for other in earlier.parts):
            continue
        seen.add(key)
        label = f"{row.name} ({row.number})" if row.number else row.name
        out.append(schemas.MatchOut(kind="part", fault_category=None, part_name=row.name, part_number=row.number, label=label))
    return out


def _candidates(later: Repair, dated: list[Repair], window_days: int) -> list[Repair]:
    """The dated repairs that may be `later`'s earlier repair, oldest first (`dated` is sorted)."""
    assert later.day is not None and later.start is not None
    return [
        e
        for e in dated
        if e is not later
        and e.day is not None
        and e.day < later.day
        and e.day <= later.start
        and (later.start - e.day).days <= window_days
    ]


def find_repeats(repairs: list[Repair], window_days: int) -> Result:
    """The pairs and the could-not-compare list of one instrument's taking-part repairs."""
    result = Result(repairs=list(repairs))
    dated = sorted((r for r in repairs if r.day is not None), key=Repair.order_key)
    for later in dated:
        candidates = _candidates(later, dated, window_days)
        if not candidates:
            continue
        if later.checked:
            for earlier in reversed(candidates):  # nearest first
                if earlier.checked:
                    matched = match(later, earlier)
                    if matched:
                        result.pairs.append(Pair(earlier, later, matched))
                        break
            else:
                blank = [e for e in candidates if not e.comparable]
                if blank:
                    result.could_not_compare.append(CouldNotCompare(blank[-1], later, "earlier"))
        else:
            nearest = candidates[-1]
            result.could_not_compare.append(CouldNotCompare(nearest, later, "later" if nearest.comparable else "both"))
    return result


def _by_instrument(reports: list[models.Report], window_days: int) -> Result:
    """The engine run one instrument at a time, the answers put together."""
    grouped: dict[uuid.UUID | None, list[Repair]] = defaultdict(list)
    for report in reports:
        grouped[report.instrument_id].append(read_repair(report))
    total = Result()
    for repairs in grouped.values():
        found = find_repeats(repairs, window_days)
        total.repairs.extend(found.repairs)
        total.pairs.extend(found.pairs)
        total.could_not_compare.extend(found.could_not_compare)
    return total


def _taking_part(db: Session) -> Query[models.Report]:
    """Finalized repairs on an instrument (with or without a model): D-4."""
    return finalized_repairs_base_query(db)


def _instrument_repairs(db: Session, instrument_id: uuid.UUID) -> list[models.Report]:
    return _taking_part(db).filter(models.Report.instrument_id == instrument_id).all()


def _newest_later_first(item: Pair | CouldNotCompare) -> tuple:
    assert item.later.day is not None
    return (-item.later.day.toordinal(), str(item.later.report.id))


def _not_checked(result: Result) -> schemas.RepeatNotCheckedOut:
    return schemas.RepeatNotCheckedOut(without_date=result.without_date, nothing_to_compare=result.nothing_to_compare)


def _pair_out(pair: Pair) -> schemas.RepeatPairOut:
    assert pair.earlier.day and pair.later.day and pair.later.start
    return schemas.RepeatPairOut(
        earlier_report_id=pair.earlier.report.id,
        earlier_date=pair.earlier.day,
        later_report_id=pair.later.report.id,
        later_date=pair.later.day,
        later_start_date=pair.later.start,
        later_start_from=pair.later.start_from,
        days_between=pair.days_between,
        matched=pair.matched,
    )


def _could_not_compare_out(item: CouldNotCompare) -> schemas.CouldNotCompareOut:
    assert item.earlier.day and item.later.day
    return schemas.CouldNotCompareOut(
        earlier_report_id=item.earlier.report.id,
        earlier_date=item.earlier.day,
        later_report_id=item.later.report.id,
        later_date=item.later.day,
        days_between=item.days_between,
        missing=item.missing,
    )


def instrument_repeat_repairs(
    db: Session, instrument_id: uuid.UUID, window_days: int, today: date
) -> schemas.InstrumentRepeatRepairsOut:
    """The instrument's repeat repairs, newest later repair first (AC-01 to AC-05, AC-21, AC-23)."""
    if db.get(models.Instrument, instrument_id) is None:
        raise NotFoundError("Instrument not found")
    result = find_repeats([read_repair(r) for r in _instrument_repairs(db, instrument_id)], window_days)
    return schemas.InstrumentRepeatRepairsOut(
        window_days=window_days,
        repairs=len(result.repairs),
        repairs_checked=result.checked,
        not_checked=_not_checked(result),
        repeats=[_pair_out(p) for p in sorted(result.pairs, key=_newest_later_first)],
        could_not_compare=[_could_not_compare_out(c) for c in sorted(result.could_not_compare, key=_newest_later_first)],
    )


def _link(other: Repair, pair: Pair) -> schemas.RepeatLinkOut:
    assert other.day is not None
    return schemas.RepeatLinkOut(report_id=other.report.id, report_date=other.day, days_between=pair.days_between, matched=pair.matched)


def _report_not_checked_reason(report: models.Report) -> schemas.RepeatNotCheckedReason | None:
    snapshot = report.template_snapshot or {}
    if report.status != models.ReportStatus.finalized or snapshot.get("report_type") != models.ReportType.repair.value:
        return "not_a_finalized_repair"
    if report.instrument_id is None:
        return "no_instrument"
    if report.report_date is None:
        return "without_date"
    if not read_repair(report).comparable:
        return "nothing_to_compare"
    return None


def report_repeat_repair(db: Session, report_id: uuid.UUID, window_days: int, today: date) -> schemas.ReportRepeatRepairOut:
    """The lines on one report's page: what it repeats, and what repeated it (AC-06, AC-07, D-10)."""
    report = db.get(models.Report, report_id)
    if report is None:
        raise NotFoundError("Report not found")
    reason = _report_not_checked_reason(report)
    if reason is not None:
        return schemas.ReportRepeatRepairOut(window_days=window_days, checked=False, not_checked_reason=reason, repeat_of=None, followed_by=[])
    assert report.instrument_id is not None
    result = find_repeats([read_repair(r) for r in _instrument_repairs(db, report.instrument_id)], window_days)
    repeat_of = next((_link(p.earlier, p) for p in result.pairs if p.later.report.id == report.id), None)
    followed = sorted((p for p in result.pairs if p.earlier.report.id == report.id), key=lambda p: p.later.order_key())
    return schemas.ReportRepeatRepairOut(
        window_days=window_days,
        checked=True,
        not_checked_reason=None,
        repeat_of=repeat_of,
        followed_by=[_link(p.later, p) for p in followed],
    )


def model_repeat_repairs(db: Session, model_id: uuid.UUID, window_days: int, today: date) -> schemas.ModelRepeatRepairsOut:
    """The model's figures: r of n checked repairs came back, per unit too (AC-09 to AC-11). The repairs are
    the same as Reliability's repair_count: finalized repairs of the instruments now on this model."""
    if db.get(models.InstrumentModel, model_id) is None:
        raise NotFoundError("Model not found")
    units = (
        db.query(models.Instrument)
        .filter(models.Instrument.model_id == model_id)
        .order_by(models.Instrument.name, models.Instrument.serial_number)
        .all()
    )
    reports = _taking_part(db).filter(models.Instrument.model_id == model_id).all()
    result = _by_instrument(reports, window_days)
    per_unit: dict[uuid.UUID | None, int] = defaultdict(int)
    for pair in result.pairs:
        per_unit[pair.later.report.instrument_id] += 1
    n, r = result.checked, len(result.pairs)
    enough = n >= MIN_REPAIRS
    return schemas.ModelRepeatRepairsOut(
        window_days=window_days,
        min_repairs=MIN_REPAIRS,
        repairs=len(result.repairs),
        repairs_checked=n,
        repeat_count=r,
        enough_data=enough,
        share=round(r / n, 4) if enough else None,
        not_checked=_not_checked(result),
        could_not_compare=len(result.could_not_compare),
        units=[
            schemas.ModelRepeatUnitOut(instrument_id=u.id, name=u.name, serial_number=u.serial_number, repeat_count=per_unit.get(u.id, 0))
            for u in units
        ],
    )


def home_repeat_repairs(db: Session, window_days: int, today: date, show_all: bool = False) -> schemas.HomeRepeatRepairsOut:
    """Repeat repairs on every instrument whose later repair was finalized on or after 00:00 UTC of
    today - HOME_DAYS (as /home/summary counts), newest finalized first; the first HOME_LIMIT unless
    `show_all` (AC-13 to AC-15, D-9). A repair with no finalized_at is never listed."""
    since = _start_of(today - timedelta(days=HOME_DAYS))
    recent = (
        _taking_part(db)
        .filter(models.Report.finalized_at.isnot(None), models.Report.finalized_at >= since)
        .with_entities(models.Report.instrument_id)
        .distinct()
    )
    reports = (
        _taking_part(db)
        .options(joinedload(models.Report.instrument))
        .filter(models.Report.instrument_id.in_(recent.scalar_subquery()))
        .all()
    )
    result = _by_instrument(reports, window_days)
    listed = []
    for pair in result.pairs:
        finalized_at = pair.later.report.finalized_at
        if finalized_at is not None and finalized_at >= since:
            listed.append((finalized_at, pair))
    listed.sort(key=lambda fp: (-fp[0].timestamp(), *_newest_later_first(fp[1])))
    shown = listed if show_all else listed[:HOME_LIMIT]
    items = []
    for finalized_at, pair in shown:
        instrument = pair.later.report.instrument
        assert instrument is not None and pair.earlier.day and pair.later.day  # the query joins the instrument
        items.append(
            schemas.HomeRepeatRepairItemOut(
                instrument_id=instrument.id,
                model=instrument.model,
                serial_number=instrument.serial_number,
                later_report_id=pair.later.report.id,
                later_date=pair.later.day,
                later_finalized_at=finalized_at,
                earlier_report_id=pair.earlier.report.id,
                earlier_date=pair.earlier.day,
                days_between=pair.days_between,
                matched=pair.matched,
            )
        )
    return schemas.HomeRepeatRepairsOut(
        window_days=window_days, days=HOME_DAYS, total=len(listed), more=len(listed) - len(items), items=items
    )
