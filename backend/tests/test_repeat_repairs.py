"""Repeat repair flag: the engine (services/repeat_repairs.py) with a fixed `today` and window.

Invented models, makers and TST- serial numbers only (AC-22). Reports are written straight to the database,
as the reliability and fleet pattern tests do.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import update

from app import models
from app.services.domain_errors import NotFoundError
from app.services.repeat_repairs import (
    HOME_DAYS,
    HOME_LIMIT,
    home_repeat_repairs,
    instrument_repeat_repairs,
    model_repeat_repairs,
    report_repeat_repair,
)

TODAY = date(2026, 12, 16)
WINDOW = 365
D0 = date(2025, 6, 1)  # an earlier repair's service date
MAKER = "Invented Maker"


def day(n: int) -> date:
    return D0 + timedelta(days=n)


def _unit(client, serial, model="Invented Model 200", name=None):
    body = {"name": name or f"Unit {serial}", "model": model, "serial_number": serial, "manufacturer": MAKER}
    r = client.post("/instruments", json=body)
    assert r.status_code == 201, r.text
    return uuid.UUID(r.json()["id"])


def _template(client, model="Invented Model 200", report_type="repair"):
    r = client.post(
        "/report-templates",
        json={"instrument_type": "flow_cytometer", "report_type": report_type, "model": model, "fields": [{"name": "summary", "type": "text"}]},
    )
    assert r.status_code == 201, r.text
    return uuid.UUID(r.json()["id"])


def _report(
    db,
    unit,
    template,
    when,
    *,
    fault=None,
    parts=None,
    raw_parts=None,
    noticed=None,
    status=models.ReportStatus.finalized,
    finalized_at=None,
    created_at=None,
):
    fields: dict = {}
    if fault is not None:
        fields["fault_category"] = fault
    if parts is not None:
        fields["components_replaced"] = [{"part_name": n, "part_number": num, "qty": 1} for n, num in parts]
    if raw_parts is not None:
        fields["components_replaced"] = raw_parts
    report = models.Report(
        instrument_id=unit,
        template_id=template,
        status=status,
        report_date=when,
        fault_noticed_date=noticed,
        extracted_fields=fields,
        finalized_at=finalized_at,
    )
    if created_at is not None:
        report.created_at = created_at
    db.add(report)
    db.commit()
    return report.id


def _inst(db, unit, window=WINDOW):
    db.expire_all()
    return instrument_repeat_repairs(db, unit, window, TODAY)


def _pairs(db, unit, window=WINDOW):
    return [(p.earlier_report_id, p.later_report_id) for p in _inst(db, unit, window).repeats]


@pytest.fixture()
def setup(client):
    """A repair template and a factory for fresh units of one invented model."""
    template = _template(client)
    counter = iter(range(1, 1000))

    def unit():
        return _unit(client, f"TST-{next(counter):04d}")

    return template, unit


# AC-01, R-3, D-6: what matches -------------------------------------------------------------------


def test_same_fault_category_makes_a_pair(db_session, setup):
    t, unit = setup
    u = unit()
    a = _report(db_session, u, t, day(0), fault=["Fluidics", "Laser"])
    b = _report(db_session, u, t, day(79), fault=["Optics", "Fluidics"])
    out = _inst(db_session, u)
    [p] = out.repeats
    assert (p.earlier_report_id, p.later_report_id, p.days_between) == (a, b, 79)
    assert (p.earlier_date, p.later_date, p.later_start_date, p.later_start_from) == (day(0), day(79), day(79), "report_date")
    assert [m.model_dump() for m in p.matched] == [
        {"kind": "fault_category", "fault_category": "Fluidics", "part_name": None, "part_number": None, "label": "Fluidics"}
    ]


def test_same_part_number_makes_a_pair_whatever_the_names(db_session, setup):
    t, unit = setup
    u = unit()
    a = _report(db_session, u, t, day(0), parts=[("Flow cell", "1234-56")])
    b = _report(db_session, u, t, day(30), parts=[("Seal", "9"), ("Flow  Cell assy", " 1234 - 56 "), ("Other", "1234-56")])
    [p] = _inst(db_session, u).repeats
    assert (p.earlier_report_id, p.later_report_id) == (a, b)
    # The part shows once, as written on the later report.
    assert [(m.kind, m.part_name, m.part_number, m.label) for m in p.matched] == [
        ("part", "Flow  Cell assy", "1234 - 56", "Flow  Cell assy (1234 - 56)")
    ]


def test_part_name_matches_ignoring_case_and_spacing_when_one_row_has_no_number(db_session, setup):
    t, unit = setup
    u = unit()
    a = _report(db_session, u, t, day(0), parts=[("Flow Cell", "1234-56")])
    b = _report(db_session, u, t, day(30), parts=[("flowcell", None)])
    [p] = _inst(db_session, u).repeats
    assert (p.earlier_report_id, p.later_report_id) == (a, b)
    assert [(m.part_name, m.part_number, m.label) for m in p.matched] == [("flowcell", None, "flowcell")]


def test_different_numbers_with_the_same_name_do_not_match(db_session, setup):
    t, unit = setup
    u = unit()
    _report(db_session, u, t, day(0), parts=[("Flow cell", "1111")])
    _report(db_session, u, t, day(30), parts=[("Flow cell", "2222")])
    out = _inst(db_session, u)
    assert out.repeats == [] and out.could_not_compare == [] and out.repairs_checked == 2


def test_nothing_shared_is_no_pair(db_session, setup):
    t, unit = setup
    u = unit()
    _report(db_session, u, t, day(0), fault=["Laser"], parts=[("Lens", None)])
    _report(db_session, u, t, day(30), fault=["Fluidics"], parts=[("Seal", None)])
    assert _inst(db_session, u).repeats == []


def test_categories_come_first_then_parts(db_session, setup):
    t, unit = setup
    u = unit()
    _report(db_session, u, t, day(0), fault=["Laser", "Fluidics"], parts=[("Lens", "L1"), ("Seal", None)])
    _report(db_session, u, t, day(10), fault=["Fluidics", "Laser"], parts=[("seal", None), ("Lens", "L1")])
    [p] = _inst(db_session, u).repeats
    assert [m.label for m in p.matched] == ["Fluidics", "Laser", "seal", "Lens (L1)"]


# AC-01, D-7: dates and the window ----------------------------------------------------------------


def test_window_edge_365_pairs_366_does_not(db_session, setup):
    t, unit = setup
    u1, u2 = unit(), unit()
    _report(db_session, u1, t, day(0), fault=["Laser"])
    _report(db_session, u1, t, day(365), fault=["Laser"])
    _report(db_session, u2, t, day(0), fault=["Laser"])
    _report(db_session, u2, t, day(366), fault=["Laser"])
    assert len(_pairs(db_session, u1)) == 1
    assert _pairs(db_session, u2) == []


def test_a_smaller_window_passed_in_changes_the_result(db_session, setup):
    t, unit = setup
    u = unit()
    _report(db_session, u, t, day(0), fault=["Laser"])
    _report(db_session, u, t, day(45), fault=["Laser"])
    assert len(_pairs(db_session, u, 365)) == 1
    assert len(_pairs(db_session, u, 45)) == 1
    out = _inst(db_session, u, 30)
    assert out.repeats == [] and out.window_days == 30


def test_fault_noticed_date_is_the_start(db_session, setup):
    t, unit = setup
    u = unit()
    a = _report(db_session, u, t, day(0), fault=["Laser"])
    b = _report(db_session, u, t, day(400), fault=["Laser"], noticed=day(300))  # starts 300 days after
    [p] = _inst(db_session, u).repeats
    assert (p.earlier_report_id, p.later_report_id) == (a, b)
    assert (p.later_start_date, p.later_start_from, p.days_between) == (day(300), "fault_noticed", 400)


def test_fault_noticed_after_the_report_date_is_ignored(db_session, setup):
    t, unit = setup
    u = unit()
    _report(db_session, u, t, day(0), fault=["Laser"])
    _report(db_session, u, t, day(300), fault=["Laser"], noticed=day(500))
    [p] = _inst(db_session, u).repeats
    assert (p.later_start_date, p.later_start_from) == (day(300), "report_date")


def test_a_fault_noticed_before_the_earlier_repair_does_not_pair_with_it(db_session, setup):
    t, unit = setup
    u = unit()
    _report(db_session, u, t, day(0), fault=["Laser"])
    _report(db_session, u, t, day(10), fault=["Laser"], noticed=day(-5))
    out = _inst(db_session, u)
    assert out.repeats == [] and out.could_not_compare == []


# AC-05, R-7: same day, chains, nearest -----------------------------------------------------------


def test_same_day_repairs_never_pair(db_session, setup):
    t, unit = setup
    u = unit()
    _report(db_session, u, t, day(0), fault=["Laser"])
    _report(db_session, u, t, day(0), fault=["Laser"])
    assert _pairs(db_session, u) == []


def test_a_chain_pairs_each_later_repair_with_the_one_before(db_session, setup):
    t, unit = setup
    u = unit()
    a = _report(db_session, u, t, day(0), fault=["Laser"])
    b = _report(db_session, u, t, day(50), fault=["Laser"])
    c = _report(db_session, u, t, day(100), fault=["Laser"])
    assert _pairs(db_session, u) == [(b, c), (a, b)]  # newest later repair first


def test_the_nearest_matching_earlier_repair_is_chosen(db_session, setup):
    t, unit = setup
    u = unit()
    a = _report(db_session, u, t, day(0), fault=["Laser"])
    _report(db_session, u, t, day(20), fault=["Optics"])  # nearer but does not match
    c = _report(db_session, u, t, day(40), fault=["Laser"])
    assert _pairs(db_session, u) == [(a, c)]


def test_a_tie_on_the_date_goes_to_the_later_created(db_session, setup):
    t, unit = setup
    u = unit()
    base = datetime(2025, 6, 2, tzinfo=timezone.utc)
    _report(db_session, u, t, day(0), fault=["Laser"], created_at=base + timedelta(hours=2))
    second = _report(db_session, u, t, day(0), fault=["Laser"], created_at=base + timedelta(hours=5))
    c = _report(db_session, u, t, day(40), fault=["Laser"])
    assert _pairs(db_session, u) == [(second, c)]


def test_an_earlier_repair_followed_by_two_repeats_lists_both(db_session, setup):
    t, unit = setup
    u = unit()
    a = _report(db_session, u, t, day(0), fault=["Laser"], parts=[("Pump", "P-1")])
    b = _report(db_session, u, t, day(30), fault=["Laser"])
    c = _report(db_session, u, t, day(60), parts=[("Pump", "P-1")])  # matches a, not b
    assert _pairs(db_session, u) == [(a, c), (a, b)]
    db_session.expire_all()
    out = report_repeat_repair(db_session, a, WINDOW, TODAY)
    assert out.repeat_of is None and [f.report_id for f in out.followed_by] == [b, c]


# AC-16 to AC-18, AC-20: which reports take part ---------------------------------------------------


def test_pm_installation_drafts_and_reports_in_review_never_pair_or_count(client, db_session, setup):
    t, unit = setup
    pm = _template(client, report_type="preventive_maintenance")
    install = _template(client, report_type="installation_upgrade")
    u = unit()
    part = [("Laser module", "LM-7")]
    _report(db_session, u, pm, day(0), fault=["Laser"], parts=part)
    _report(db_session, u, install, day(10), fault=["Laser"], parts=part)
    _report(db_session, u, t, day(20), fault=["Laser"], parts=part, status=models.ReportStatus.draft)
    _report(db_session, u, t, day(30), fault=["Laser"], parts=part, status=models.ReportStatus.in_review)
    lone = _report(db_session, u, t, day(40), fault=["Laser"], parts=part)
    _report(db_session, u, pm, day(50), fault=["Laser"], parts=part)
    _report(db_session, u, install, day(60), fault=["Laser"], parts=part)
    out = _inst(db_session, u)
    assert (out.repairs, out.repairs_checked, out.repeats, out.could_not_compare) == (1, 1, [], [])
    db_session.expire_all()
    assert report_repeat_repair(db_session, lone, WINDOW, TODAY).followed_by == []


def test_a_second_visit_to_fit_a_part_on_order_is_flagged(db_session, setup):
    t, unit = setup
    u = unit()
    a = _report(db_session, u, t, day(0), fault=["Fluidics"])  # part ordered
    b = _report(db_session, u, t, day(7), parts=[("Sheath pump", "SP-2")], fault=["Fluidics"])  # fitted
    assert _pairs(db_session, u) == [(a, b)]


# AC-11, AC-21, R-4, D-8: not checked and could not compare ----------------------------------------


def test_not_checked_repairs_are_counted_and_never_paired(db_session, setup):
    t, unit = setup
    u = unit()
    _report(db_session, u, t, None, fault=["Laser"])  # no report date
    _report(db_session, u, t, day(0))  # no category, no parts table
    _report(db_session, u, t, day(400), raw_parts="Lens")  # not a list
    _report(db_session, u, t, day(800), raw_parts=[])  # empty
    _report(db_session, u, t, day(1200), raw_parts=["Lens", {"part_number": "9"}, {"part_name": "  "}])  # no usable row
    _report(db_session, u, t, day(1600), fault=[], parts=[("Lens", None)])
    out = _inst(db_session, u)
    assert out.repairs == 6 and out.repairs_checked == 1
    assert out.not_checked.model_dump() == {"without_date": 1, "nothing_to_compare": 4}
    assert out.repeats == [] and out.could_not_compare == []


def test_could_not_compare_names_the_side_with_nothing(db_session, setup):
    t, unit = setup
    earlier_blank, later_blank, both_blank = unit(), unit(), unit()
    e1 = _report(db_session, earlier_blank, t, day(0))
    l1 = _report(db_session, earlier_blank, t, day(22), fault=["Laser"])
    e2 = _report(db_session, later_blank, t, day(0), fault=["Laser"])
    l2 = _report(db_session, later_blank, t, day(22), raw_parts=[])
    e3 = _report(db_session, both_blank, t, day(0))
    l3 = _report(db_session, both_blank, t, day(22))
    for u, e, later, missing in ((earlier_blank, e1, l1, "earlier"), (later_blank, e2, l2, "later"), (both_blank, e3, l3, "both")):
        out = _inst(db_session, u)
        assert out.repeats == []
        [c] = out.could_not_compare
        assert (c.earlier_report_id, c.later_report_id, c.days_between, c.missing) == (e, later, 22, missing)
        assert (c.earlier_date, c.later_date) == (day(0), day(22))


def test_a_paired_repair_is_not_also_listed_as_could_not_compare(db_session, setup):
    t, unit = setup
    u = unit()
    a = _report(db_session, u, t, day(0), fault=["Laser"])
    blank = _report(db_session, u, t, day(10))  # nothing to compare, nearer than a for c
    c = _report(db_session, u, t, day(20), fault=["Laser"])
    out = _inst(db_session, u)
    assert [(p.earlier_report_id, p.later_report_id) for p in out.repeats] == [(a, c)]
    assert [(x.earlier_report_id, x.later_report_id, x.missing) for x in out.could_not_compare] == [(a, blank, "later")]


def test_an_unpaired_repair_with_no_candidate_in_the_window_is_not_listed(db_session, setup):
    t, unit = setup
    u = unit()
    _report(db_session, u, t, day(0))
    _report(db_session, u, t, day(500), fault=["Laser"])
    assert _inst(db_session, u).could_not_compare == []


# AC-02 to AC-04: the instrument response ----------------------------------------------------------


def test_instrument_order_and_counts(db_session, setup):
    t, unit = setup
    u = unit()
    a = _report(db_session, u, t, day(0), fault=["Laser"])
    z = _report(db_session, u, t, day(50), parts=[("Lens", None)])
    b = _report(db_session, u, t, day(100), fault=["Laser"])
    c = _report(db_session, u, t, day(100), parts=[("Lens", None)])
    d = _report(db_session, u, t, day(200), parts=[("Lens", None)])
    out = _inst(db_session, u)
    assert out.window_days == WINDOW and out.repairs == 5 and out.repairs_checked == 5
    same_day = sorted([(a, b), (z, c)], key=lambda pair: str(pair[1]))  # a tie on the later date: by later id
    assert [(p.earlier_report_id, p.later_report_id) for p in out.repeats] == [(c, d), *same_day]


def test_an_instrument_with_no_repeat_repair_has_empty_lists(db_session, setup):
    t, unit = setup
    u = unit()
    out = _inst(db_session, u)
    assert (out.repairs, out.repairs_checked, out.repeats, out.could_not_compare) == (0, 0, [], [])
    assert out.not_checked.model_dump() == {"without_date": 0, "nothing_to_compare": 0}


def test_unknown_ids_raise_not_found(db_session):
    with pytest.raises(NotFoundError, match="Instrument not found"):
        instrument_repeat_repairs(db_session, uuid.uuid4(), WINDOW, TODAY)
    with pytest.raises(NotFoundError, match="Report not found"):
        report_repeat_repair(db_session, uuid.uuid4(), WINDOW, TODAY)
    with pytest.raises(NotFoundError, match="Model not found"):
        model_repeat_repairs(db_session, uuid.uuid4(), WINDOW, TODAY)


# AC-06, AC-07, D-10: the report lines ------------------------------------------------------------


def test_report_lines_and_not_checked_reasons(client, db_session, setup):
    t, unit = setup
    pm = _template(client, report_type="preventive_maintenance")
    u = unit()
    a = _report(db_session, u, t, day(0), fault=["Laser"])
    b = _report(db_session, u, t, day(79), fault=["Laser"])
    draft = _report(db_session, u, t, day(90), fault=["Laser"], status=models.ReportStatus.draft)
    pm_report = _report(db_session, u, pm, day(91), fault=["Laser"])
    undated = _report(db_session, u, t, None, fault=["Laser"])
    blank = _report(db_session, u, t, day(95))
    no_unit = _report(db_session, None, t, day(96), fault=["Laser"])
    db_session.expire_all()

    later = report_repeat_repair(db_session, b, WINDOW, TODAY)
    assert later.checked is True and later.not_checked_reason is None and later.followed_by == []
    assert later.repeat_of is not None
    assert (later.repeat_of.report_id, later.repeat_of.report_date, later.repeat_of.days_between) == (a, day(0), 79)
    assert [m.label for m in later.repeat_of.matched] == ["Laser"]

    earlier = report_repeat_repair(db_session, a, WINDOW, TODAY)
    assert earlier.repeat_of is None
    [f] = earlier.followed_by
    assert (f.report_id, f.report_date, f.days_between) == (b, day(79), 79)

    for rid, reason in (
        (draft, "not_a_finalized_repair"),
        (pm_report, "not_a_finalized_repair"),
        (undated, "without_date"),
        (blank, "nothing_to_compare"),
        (no_unit, "no_instrument"),
    ):
        out = report_repeat_repair(db_session, rid, WINDOW, TODAY)
        assert (out.checked, out.not_checked_reason, out.repeat_of, out.followed_by) == (False, reason, None, [])


# AC-09 to AC-11: model figures --------------------------------------------------------------------


def _model_id(db, name):
    return db.query(models.InstrumentModel).filter_by(name=name).one().id


def test_model_figures(client, db_session):
    model = "Invented Model 300"
    t = _template(client, model)
    a = _unit(client, "TST-0301", model, name="Unit B")
    b = _unit(client, "TST-0302", model, name="Unit A")
    _unit(client, "TST-0303", model, name="Unit C")  # no repairs
    _report(db_session, a, t, day(0), fault=["Laser"])
    _report(db_session, a, t, day(30), fault=["Laser"])
    _report(db_session, a, t, day(60), fault=["Laser"])
    _report(db_session, b, t, day(0), parts=[("Lens", None)])
    _report(db_session, b, t, day(10))  # nothing to compare: could not compare (later)
    _report(db_session, b, t, None, fault=["Laser"])  # without date
    db_session.expire_all()
    out = model_repeat_repairs(db_session, _model_id(db_session, model), WINDOW, TODAY)
    assert (out.window_days, out.min_repairs, out.repairs, out.repairs_checked, out.repeat_count) == (WINDOW, 3, 6, 4, 2)
    assert out.enough_data is True and out.share == 0.5
    assert out.not_checked.model_dump() == {"without_date": 1, "nothing_to_compare": 1}
    assert out.could_not_compare == 1
    assert [(u.name, u.serial_number, u.repeat_count) for u in out.units] == [("Unit A", "TST-0302", 0), ("Unit B", "TST-0301", 2), ("Unit C", "TST-0303", 0)]
    reliability = client.get(f"/instrument-models/{_model_id(db_session, model)}/reliability").json()
    assert reliability["repair_count"] == out.repairs


def test_model_share_is_withheld_below_three_checked_repairs(client, db_session):
    model = "Invented Model 310"
    t = _template(client, model)
    a = _unit(client, "TST-0311", model)
    _report(db_session, a, t, day(0), fault=["Laser"])
    _report(db_session, a, t, day(30), fault=["Laser"])
    _report(db_session, a, t, None, fault=["Laser"])
    db_session.expire_all()
    out = model_repeat_repairs(db_session, _model_id(db_session, model), WINDOW, TODAY)
    assert (out.repairs, out.repairs_checked, out.repeat_count, out.enough_data, out.share) == (3, 2, 1, False, None)


def test_an_instrument_with_no_model_is_checked_on_its_own_endpoint(client, db_session, setup):
    t, unit = setup
    u = unit()
    a = _report(db_session, u, t, day(0), fault=["Laser"])
    b = _report(db_session, u, t, day(30), fault=["Laser"])
    db_session.execute(update(models.Instrument).where(models.Instrument.id == u).values(model_id=None))
    db_session.commit()
    assert _pairs(db_session, u) == [(a, b)]


# AC-13 to AC-15, D-9: Home ------------------------------------------------------------------------


def _home(db, show_all=False):
    db.expire_all()
    return home_repeat_repairs(db, WINDOW, TODAY, show_all=show_all)


def at(d: date, hour: int = 12) -> datetime:
    return datetime(d.year, d.month, d.day, hour, tzinfo=timezone.utc)


def test_home_lists_pairs_finalized_in_the_last_30_days(client, db_session, setup):
    t, unit = setup
    edge = TODAY - timedelta(days=HOME_DAYS)
    u1, u2, u3 = unit(), unit(), unit()
    e1 = _report(db_session, u1, t, date(2026, 9, 1), fault=["Laser"], finalized_at=at(date(2026, 9, 2)))
    l1 = _report(db_session, u1, t, date(2026, 11, 10), fault=["Laser"], finalized_at=datetime(edge.year, edge.month, edge.day, tzinfo=timezone.utc))
    _report(db_session, u2, t, date(2026, 9, 1), fault=["Laser"], finalized_at=at(date(2026, 9, 2)))
    _report(db_session, u2, t, date(2026, 11, 10), fault=["Laser"], finalized_at=datetime(edge.year, edge.month, edge.day, tzinfo=timezone.utc) - timedelta(seconds=1))
    _report(db_session, u3, t, date(2026, 9, 1), fault=["Laser"])
    _report(db_session, u3, t, date(2026, 12, 1), fault=["Laser"])  # no finalized_at: never listed
    out = _home(db_session)
    assert (out.window_days, out.days, out.total, out.more) == (WINDOW, 30, 1, 0)
    [item] = out.items
    assert (item.earlier_report_id, item.later_report_id, item.instrument_id) == (e1, l1, u1)
    assert (item.model, item.serial_number) == ("Invented Model 200", "TST-0001")
    assert (item.earlier_date, item.later_date, item.days_between) == (date(2026, 9, 1), date(2026, 11, 10), 70)
    assert [m.label for m in item.matched] == ["Laser"]


def test_home_leaves_out_an_older_pair_on_an_instrument_with_a_recent_one(client, db_session, setup):
    t, unit = setup
    u = unit()
    _report(db_session, u, t, date(2026, 1, 1), fault=["Laser"], finalized_at=at(date(2026, 1, 2)))
    _report(db_session, u, t, date(2026, 3, 1), fault=["Laser"], finalized_at=at(date(2026, 3, 2)))  # old pair
    recent = _report(db_session, u, t, date(2026, 12, 1), fault=["Laser"], finalized_at=at(date(2026, 12, 2)))
    out = _home(db_session)
    assert out.total == 1 and [i.later_report_id for i in out.items] == [recent]


def test_home_order_limit_and_all(client, db_session, setup):
    t, unit = setup
    expected = []
    for i in range(8):
        u = unit()
        _report(db_session, u, t, date(2026, 6, 1), fault=["Laser"], finalized_at=at(date(2026, 6, 2)))
        later = _report(db_session, u, t, date(2026, 12, 1), fault=["Laser"], finalized_at=at(date(2026, 12, 1 + i)))
        expected.append(later)
    expected.reverse()  # newest finalized first
    out = _home(db_session)
    assert (out.total, out.more, len(out.items)) == (8, 2, HOME_LIMIT)
    assert [i.later_report_id for i in out.items] == expected[:HOME_LIMIT]
    every = _home(db_session, show_all=True)
    assert (every.total, every.more) == (8, 0) and [i.later_report_id for i in every.items] == expected


def test_home_tie_on_finalized_at_goes_to_the_newer_later_date(client, db_session, setup):
    t, unit = setup
    u1, u2 = unit(), unit()
    same = at(date(2026, 12, 10))
    _report(db_session, u1, t, date(2026, 6, 1), fault=["Laser"])
    older = _report(db_session, u1, t, date(2026, 11, 1), fault=["Laser"], finalized_at=same)
    _report(db_session, u2, t, date(2026, 6, 1), fault=["Laser"])
    newer = _report(db_session, u2, t, date(2026, 12, 1), fault=["Laser"], finalized_at=same)
    assert [i.later_report_id for i in _home(db_session).items] == [newer, older]


def test_home_with_none_in_the_period_is_empty(db_session):
    out = _home(db_session)
    assert (out.total, out.more, out.items) == (0, 0, [])


# AC-08: the flag follows the data -----------------------------------------------------------------


def test_the_flag_follows_the_stored_data(client, db_session, setup):
    t, unit = setup
    pm = _template(client, report_type="preventive_maintenance")
    u, other = unit(), unit()
    a = _report(db_session, u, t, day(0), fault=["Laser"], parts=[("Lens", "L1")])
    b = _report(db_session, u, t, day(30), fault=["Laser"])
    assert _pairs(db_session, u) == [(a, b)]

    def edit(report_id, **values):
        report = db_session.get(models.Report, report_id)
        for key, value in values.items():
            setattr(report, key, value)
        db_session.commit()

    edit(b, extracted_fields={"fault_category": ["Optics"]})  # category changed
    assert _pairs(db_session, u) == []
    edit(b, extracted_fields={"components_replaced": [{"part_name": "lens", "part_number": "L1"}]})  # parts
    assert _pairs(db_session, u) == [(a, b)]
    edit(b, report_date=day(400))  # dates
    assert _pairs(db_session, u) == []
    edit(b, report_date=day(30), status=models.ReportStatus.in_review)  # reopened
    assert _pairs(db_session, u) == []
    edit(b, status=models.ReportStatus.finalized)
    assert _pairs(db_session, u) == [(a, b)]
    edit(a, template_id=pm)  # template changed to preventive maintenance
    assert _pairs(db_session, u) == []
    edit(a, template_id=t)
    assert _pairs(db_session, u) == [(a, b)]
    edit(b, instrument_id=other)  # moved to another instrument
    assert _pairs(db_session, u) == [] and _pairs(db_session, other) == []
    edit(b, instrument_id=u)
    assert _pairs(db_session, u) == [(a, b)]
    db_session.delete(db_session.get(models.Report, a))  # deleted
    db_session.commit()
    assert _pairs(db_session, u) == []
