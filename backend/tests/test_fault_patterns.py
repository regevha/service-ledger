"""Fleet fault patterns: the engine (services/fault_patterns.py) with a fixed `today`.

Invented models, makers, institutions and serial numbers only (AC-22).
"""
from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest

from app import models
from app.services.domain_errors import NotFoundError
from app.services.fault_patterns import home_fault_patterns, model_fault_patterns

TODAY = date(2030, 6, 30)
MAKER = "Invented Maker"


def ago(days: int) -> date:
    return TODAY - timedelta(days=days)


def _unit(client, serial, model, *, institution=None, location=None, name=None):
    body = {"name": name or f"Unit {serial}", "model": model, "serial_number": serial, "manufacturer": MAKER}
    if institution:
        body["institution"] = institution
    if location:
        body["location"] = location
    r = client.post("/instruments", json=body)
    assert r.status_code == 201, r.text
    return uuid.UUID(r.json()["id"])


def _template(client, model, report_type="repair"):
    r = client.post(
        "/report-templates",
        json={"instrument_type": "flow_cytometer", "report_type": report_type, "model": model, "fields": [{"name": "summary", "type": "text"}]},
    )
    assert r.status_code == 201, r.text
    return uuid.UUID(r.json()["id"])


def _report(db, unit, template, day, *, fault=None, parts=None, status=models.ReportStatus.finalized, raw_parts=None):
    fields: dict = {}
    if fault is not None:
        fields["fault_category"] = fault
    if parts is not None:
        fields["components_replaced"] = [{"part_name": n, "part_number": num, "qty": q} for n, num, q in parts]
    if raw_parts is not None:
        fields["components_replaced"] = raw_parts
    report = models.Report(instrument_id=unit, template_id=template, status=status, report_date=day, extracted_fields=fields)
    db.add(report)
    db.commit()
    return report.id


def _model_id(db, name):
    return db.query(models.InstrumentModel).filter_by(name=name).one().id


def _patterns(db, model):
    db.expire_all()
    return model_fault_patterns(db, _model_id(db, model), TODAY)


def _by_key(out):
    return {p.key: p for p in out.patterns}


# AC-01 -----------------------------------------------------------------------------------------------


def test_two_units_40_days_apart_make_a_pattern(client, db_session):
    a, b = _unit(client, "TST-0101", "Invented Model 100"), _unit(client, "TST-0102", "Invented Model 100")
    t = _template(client, "Invented Model 100")
    _report(db_session, a, t, ago(50), fault=["Laser"])
    _report(db_session, b, t, ago(10), fault=["Laser"])
    out = _patterns(db_session, "Invented Model 100")
    assert out.min_units == 2 and out.window_days == 90 and out.new_days == 14
    assert out.today == TODAY and out.lookback_from == ago(180)
    [p] = out.patterns
    assert (p.key, p.kind, p.fault_category, p.label) == ("category:Laser", "fault_category", "Laser", "Laser")
    assert p.part_name is None and p.part_number is None
    assert (p.unit_count, p.repair_count, p.first_date, p.newest_date, p.new) == (2, 2, ago(50), ago(10), True)


def test_two_units_120_days_apart_make_no_pattern(client, db_session):
    a, b = _unit(client, "TST-0111", "Invented Model 110"), _unit(client, "TST-0112", "Invented Model 110")
    t = _template(client, "Invented Model 110")
    _report(db_session, a, t, ago(130), fault=["Laser"])
    _report(db_session, b, t, ago(10), fault=["Laser"])
    assert _patterns(db_session, "Invented Model 110").patterns == []


def test_window_edge_is_90_days_inclusive(client, db_session):
    a, b, c, d = (_unit(client, f"TST-012{i}", "Invented Model 120") for i in range(4))
    t = _template(client, "Invented Model 120")
    _report(db_session, a, t, ago(100), fault=["Optics"])
    _report(db_session, b, t, ago(10), fault=["Optics"])  # exactly 90 days: a pattern
    _report(db_session, c, t, ago(101), fault=["Fluidics"])
    _report(db_session, d, t, ago(10), fault=["Fluidics"])  # 91 days: none
    assert list(_by_key(_patterns(db_session, "Invented Model 120"))) == ["category:Optics"]


def test_a_pattern_whose_newest_repair_is_older_than_90_days_is_not_active(client, db_session):
    a, b = _unit(client, "TST-0131", "Invented Model 130"), _unit(client, "TST-0132", "Invented Model 130")
    t = _template(client, "Invented Model 130")
    _report(db_session, a, t, ago(120), fault=["Laser"])
    _report(db_session, b, t, ago(91), fault=["Laser"])
    assert _patterns(db_session, "Invented Model 130").patterns == []


# AC-02, D-7 ------------------------------------------------------------------------------------------


def test_part_by_number_whatever_the_name(client, db_session):
    a, b = _unit(client, "TST-0201", "Invented Model 200"), _unit(client, "TST-0202", "Invented Model 200")
    t = _template(client, "Invented Model 200")
    _report(db_session, a, t, ago(30), parts=[("Pump seal", "P-100", 1)])
    _report(db_session, b, t, ago(20), parts=[("Seal kit", "p -100 ", 2)])
    [p] = _patterns(db_session, "Invented Model 200").patterns
    assert (p.key, p.kind, p.part_name, p.part_number, p.label) == ("part-number:p-100", "part", "Seal kit", "p -100", "Seal kit (p -100)")
    assert p.fault_category is None and p.unit_count == 2


def test_different_numbers_are_different_parts(client, db_session):
    a, b = _unit(client, "TST-0211", "Invented Model 210"), _unit(client, "TST-0212", "Invented Model 210")
    t = _template(client, "Invented Model 210")
    _report(db_session, a, t, ago(30), parts=[("Pump seal", "P-100", 1)])
    _report(db_session, b, t, ago(20), parts=[("Pump seal", "P-200", 1)])
    assert _patterns(db_session, "Invented Model 210").patterns == []


def test_part_by_name_ignoring_case_and_spacing(client, db_session):
    a, b = _unit(client, "TST-0221", "Invented Model 220"), _unit(client, "TST-0222", "Invented Model 220")
    t = _template(client, "Invented Model 220")
    _report(db_session, a, t, ago(30), parts=[("Pump  Seal", None, 1)])
    _report(db_session, b, t, ago(20), parts=[("pumpseal", "", 1)])
    [p] = _patterns(db_session, "Invented Model 220").patterns
    assert (p.key, p.part_name, p.part_number, p.label) == ("part-name:pumpseal", "pumpseal", None, "pumpseal")


def test_different_spellings_are_not_merged(client, db_session):
    a, b = _unit(client, "TST-0231", "Invented Model 230"), _unit(client, "TST-0232", "Invented Model 230")
    t = _template(client, "Invented Model 230")
    _report(db_session, a, t, ago(30), parts=[("Pump seal", None, 1)])
    _report(db_session, b, t, ago(20), parts=[("Pump seals", None, 1)])
    assert _patterns(db_session, "Invented Model 230").patterns == []


def test_numberless_row_joins_the_one_number_its_name_carries(client, db_session):
    a, b = _unit(client, "TST-0241", "Invented Model 240"), _unit(client, "TST-0242", "Invented Model 240")
    t = _template(client, "Invented Model 240")
    _report(db_session, a, t, ago(30), parts=[("Pump seal", "P-100", 1)])
    _report(db_session, b, t, ago(20), parts=[("PUMP SEAL", None, 1)])
    [p] = _patterns(db_session, "Invented Model 240").patterns
    assert (p.key, p.part_name, p.part_number, p.label) == ("part-number:p-100", "PUMP SEAL", "P-100", "PUMP SEAL (P-100)")


def test_numberless_row_with_two_candidate_numbers_keys_by_name(client, db_session):
    a, b, c, d = (_unit(client, f"TST-025{i}", "Invented Model 250") for i in range(4))
    t = _template(client, "Invented Model 250")
    _report(db_session, a, t, ago(40), parts=[("Pump seal", "P-100", 1)])
    _report(db_session, b, t, ago(30), parts=[("Pump seal", "P-200", 1)])
    _report(db_session, c, t, ago(20), parts=[("pump seal", None, 1)])
    _report(db_session, d, t, ago(10), parts=[("Pump Seal", None, 1)])
    out = _patterns(db_session, "Invented Model 250")
    # Not transitive: the two numbered rows stay apart and the numberless ones make their own pattern.
    assert list(_by_key(out)) == ["part-name:pumpseal"]
    assert out.patterns[0].unit_count == 2 and out.patterns[0].part_number is None


def test_rows_without_a_name_or_not_objects_are_skipped(client, db_session):
    a, b = _unit(client, "TST-0261", "Invented Model 260"), _unit(client, "TST-0262", "Invented Model 260")
    t = _template(client, "Invented Model 260")
    _report(db_session, a, t, ago(30), raw_parts=[{"part_name": "", "part_number": "P-1", "qty": 1}, "Pump seal", {"part_number": "P-1"}])
    _report(db_session, b, t, ago(20), raw_parts=[{"part_name": "  ", "part_number": "P-1", "qty": 1}])
    out = _patterns(db_session, "Invented Model 260")
    assert out.patterns == [] and out.left_out.without_parts_table == 0


# AC-03 -----------------------------------------------------------------------------------------------


def test_maintenance_reports_drafts_and_reviews_make_no_pattern(client, db_session):
    units = [_unit(client, f"TST-030{i}", "Invented Model 300") for i in range(3)]
    pm = _template(client, "Invented Model 300", "preventive_maintenance")
    repair = _template(client, "Invented Model 300")
    for i, unit in enumerate(units):
        _report(db_session, unit, pm, ago(10 + i), fault=["Laser"], parts=[("Pump seal", "P-100", 1)])
    _report(db_session, units[0], repair, ago(5), fault=["Laser"], parts=[("Pump seal", "P-100", 1)], status=models.ReportStatus.draft)
    _report(db_session, units[1], repair, ago(4), fault=["Laser"], parts=[("Pump seal", "P-100", 1)], status=models.ReportStatus.in_review)
    out = _patterns(db_session, "Invented Model 300")
    assert out.patterns == [] and out.repairs_considered == 0


def test_maintenance_report_does_not_grow_a_pattern(client, db_session):
    a, b, c = (_unit(client, f"TST-031{i}", "Invented Model 310") for i in range(3))
    pm = _template(client, "Invented Model 310", "preventive_maintenance")
    repair = _template(client, "Invented Model 310")
    _report(db_session, a, repair, ago(30), fault=["Laser"])
    _report(db_session, b, repair, ago(20), fault=["Laser"])
    _report(db_session, c, pm, ago(10), fault=["Laser"])
    [p] = _patterns(db_session, "Invented Model 310").patterns
    assert (p.unit_count, p.repair_count, p.newest_date) == (2, 2, ago(20))


# AC-04, AC-05 ----------------------------------------------------------------------------------------


def test_two_repairs_on_one_unit_are_one_unit_and_two_repairs(client, db_session):
    a, b = _unit(client, "TST-0401", "Invented Model 400"), _unit(client, "TST-0402", "Invented Model 400")
    t = _template(client, "Invented Model 400")
    first = _report(db_session, a, t, ago(60), fault=["Laser"])
    second = _report(db_session, a, t, ago(40), fault=["Laser"])
    out = _patterns(db_session, "Invented Model 400")
    assert out.patterns == []  # one unit is not a pattern
    third = _report(db_session, b, t, ago(20), fault=["Laser"])
    [p] = _patterns(db_session, "Invented Model 400").patterns
    assert (p.unit_count, p.repair_count) == (2, 3)
    units = {u.serial_number: u for u in p.units}
    assert [r.report_id for r in units["TST-0401"].repairs] == [first, second]  # oldest first
    assert [r.report_date for r in units["TST-0401"].repairs] == [ago(60), ago(40)]
    assert [r.report_id for r in units["TST-0402"].repairs] == [third]


def test_a_further_unit_or_repair_grows_the_one_pattern(client, db_session):
    a, b, c = (_unit(client, f"TST-041{i}", "Invented Model 410") for i in range(3))
    t = _template(client, "Invented Model 410")
    _report(db_session, a, t, ago(80), parts=[("Pump seal", "P-100", 1)])
    _report(db_session, b, t, ago(60), parts=[("Pump seal", "P-100", 1)])
    [p] = _patterns(db_session, "Invented Model 410").patterns
    assert (p.unit_count, p.repair_count, p.newest_date) == (2, 2, ago(60))
    _report(db_session, c, t, ago(5), parts=[("Pump seal", "P-100", 1)])  # a further unit, 75 days after b
    [p] = _patterns(db_session, "Invented Model 410").patterns
    assert (p.unit_count, p.repair_count, p.first_date, p.newest_date) == (3, 3, ago(80), ago(5))
    _report(db_session, a, t, ago(1), parts=[("Pump seal", "P-100", 1)])  # a further repair on an affected unit
    [p] = _patterns(db_session, "Invented Model 410").patterns
    assert (p.unit_count, p.repair_count, p.newest_date) == (3, 4, ago(1))


def test_pattern_starts_at_the_oldest_active_anchors_window(client, db_session):
    a, b = _unit(client, "TST-0421", "Invented Model 420"), _unit(client, "TST-0422", "Invented Model 420")
    t = _template(client, "Invented Model 420")
    _report(db_session, a, t, ago(175), fault=["Laser"])  # in the lookback but before the anchor's window
    _report(db_session, a, t, ago(150), fault=["Laser"])
    _report(db_session, b, t, ago(80), fault=["Laser"])  # anchor: 70 days after a's second repair
    [p] = _patterns(db_session, "Invented Model 420").patterns
    assert (p.first_date, p.newest_date, p.unit_count, p.repair_count) == (ago(150), ago(80), 2, 2)


def test_pattern_reaches_back_through_its_oldest_active_anchor(client, db_session):
    a, b, c = (_unit(client, f"TST-045{i}", "Invented Model 450") for i in range(3))
    t = _template(client, "Invented Model 450")
    _report(db_session, a, t, ago(170), fault=["Laser"])
    _report(db_session, b, t, ago(85), fault=["Laser"])  # oldest active anchor: its window holds a's repair
    _report(db_session, c, t, ago(5), fault=["Laser"])  # also an anchor, whose window starts at b's repair
    [p] = _patterns(db_session, "Invented Model 450").patterns
    assert (p.first_date, p.newest_date, p.unit_count, p.repair_count) == (ago(170), ago(5), 3, 3)


def test_the_same_part_twice_in_one_report_is_one_repair(client, db_session):
    a, b = _unit(client, "TST-0431", "Invented Model 430"), _unit(client, "TST-0432", "Invented Model 430")
    t = _template(client, "Invented Model 430")
    _report(db_session, a, t, ago(30), parts=[("O-ring", "OR-1", 1), ("O-ring", "OR-1", 1)])
    _report(db_session, b, t, ago(20), parts=[("O-ring", "OR-1", 1)])
    [p] = _patterns(db_session, "Invented Model 430").patterns
    assert (p.unit_count, p.repair_count) == (2, 2)


def test_two_categories_on_one_report_feed_two_patterns(client, db_session):
    a, b = _unit(client, "TST-0441", "Invented Model 440"), _unit(client, "TST-0442", "Invented Model 440")
    t = _template(client, "Invented Model 440")
    _report(db_session, a, t, ago(30), fault=["Laser", "Optics", "Laser"])
    _report(db_session, b, t, ago(20), fault=["Optics", "Laser"])
    _report(db_session, b, t, ago(10), fault="Laser")  # the old one-choice shape
    out = _patterns(db_session, "Invented Model 440")
    assert [(p.key, p.repair_count) for p in out.patterns] == [("category:Laser", 3), ("category:Optics", 2)]


# AC-06, D-8 ------------------------------------------------------------------------------------------


def test_left_out_counts(client, db_session):
    a, b = _unit(client, "TST-0601", "Invented Model 600"), _unit(client, "TST-0602", "Invented Model 600")
    t = _template(client, "Invented Model 600")
    _report(db_session, a, t, None, fault=["Laser"], parts=[("Pump seal", "P-1", 1)])  # no date
    _report(db_session, b, t, None, fault=["Laser"])  # no date
    _report(db_session, a, t, ago(400), fault=["Laser"])  # before the lookback: counted nowhere
    _report(db_session, b, t, TODAY + timedelta(days=1), fault=["Laser"])  # after today
    _report(db_session, a, t, ago(20), parts=[])  # no category; an empty table is a table
    _report(db_session, b, t, ago(10), fault=["Laser"])  # no parts table
    _report(db_session, b, t, ago(5), fault=[], raw_parts="Pump seal")  # neither (not a list)
    _report(db_session, a, t, ago(3), fault=["Laser"], parts=[("Pump seal", "P-1", 1)])
    out = _patterns(db_session, "Invented Model 600")
    assert out.repairs_considered == 4
    assert out.left_out.model_dump() == {"without_date": 2, "after_today": 1, "without_fault_category": 2, "without_parts_table": 2}
    [p] = out.patterns  # the undated, future and old Laser repairs feed nothing
    assert (p.key, p.repair_count, p.first_date) == ("category:Laser", 2, ago(10))


# AC-07 and the institution of a unit -----------------------------------------------------------------


def test_units_at_two_institutions_both_count(client, db_session):
    a = _unit(client, "TST-0701", "Invented Model 700", institution="Invented University", location="Room 1", name="Beta unit")
    b = _unit(client, "TST-0702", "Invented Model 700", institution="Other Invented Institute", name="Alpha unit")
    c = _unit(client, "TST-0703", "Invented Model 700", institution="Invented University", name="Alpha unit")
    d = _unit(client, "TST-0704", "Invented Model 700", name="Gamma unit")
    t = _template(client, "Invented Model 700")
    for i, unit in enumerate((a, b, c, d)):
        _report(db_session, unit, t, ago(40 - i), fault=["Laser"])
    [p] = _patterns(db_session, "Invented Model 700").patterns
    assert p.unit_count == 4
    assert [(u.name, u.serial_number) for u in p.units] == [("Alpha unit", "TST-0702"), ("Alpha unit", "TST-0703"), ("Beta unit", "TST-0701"), ("Gamma unit", "TST-0704")]
    units = {u.serial_number: u for u in p.units}
    assert units["TST-0701"].institution == "Invented University"  # through the room
    assert units["TST-0701"].institution_id == units["TST-0703"].institution_id is not None
    assert units["TST-0704"].institution is None and units["TST-0704"].institution_id is None
    assert [(g.name, g.unit_count) for g in p.institutions] == [("Invented University", 2), ("Other Invented Institute", 1), (None, 1)]
    assert p.institutions[0].institution_id == units["TST-0701"].institution_id


def test_patterns_stay_within_one_model(client, db_session):
    a, b = _unit(client, "TST-0711", "Invented Model 710"), _unit(client, "TST-0712", "Invented Model 711")
    _report(db_session, a, _template(client, "Invented Model 710"), ago(30), fault=["Laser"])
    _report(db_session, b, _template(client, "Invented Model 711"), ago(20), fault=["Laser"])
    assert _patterns(db_session, "Invented Model 710").patterns == []
    assert home_fault_patterns(db_session, TODAY).total == 0


# AC-08 -----------------------------------------------------------------------------------------------


def test_unfinalizing_a_report_ends_the_pattern_on_the_next_call(client, db_session):
    a, b = _unit(client, "TST-0801", "Invented Model 800"), _unit(client, "TST-0802", "Invented Model 800")
    t = _template(client, "Invented Model 800")
    _report(db_session, a, t, ago(30), fault=["Laser"])
    second = _report(db_session, b, t, ago(20), fault=["Laser"])
    assert len(_patterns(db_session, "Invented Model 800").patterns) == 1
    db_session.get(models.Report, second).status = models.ReportStatus.in_review
    db_session.commit()
    assert _patterns(db_session, "Invented Model 800").patterns == []


def test_changing_a_reports_fields_changes_the_pattern_on_the_next_call(client, db_session):
    a, b = _unit(client, "TST-0811", "Invented Model 810"), _unit(client, "TST-0812", "Invented Model 810")
    t = _template(client, "Invented Model 810")
    _report(db_session, a, t, ago(30), fault=["Laser"])
    second = _report(db_session, b, t, ago(20), fault=["Laser"])
    report = db_session.get(models.Report, second)
    report.extracted_fields = {"fault_category": ["Optics"]}
    db_session.commit()
    assert _patterns(db_session, "Invented Model 810").patterns == []


def test_moving_an_instrument_to_another_model_changes_the_patterns(client, db_session):
    a = _unit(client, "TST-0821", "Invented Model 820")
    b = _unit(client, "TST-0822", "Invented Model 820")
    c = _unit(client, "TST-0823", "Invented Model 821")
    t = _template(client, "Invented Model 820")
    t2 = _template(client, "Invented Model 821")
    _report(db_session, a, t, ago(30), fault=["Laser"])
    _report(db_session, b, t, ago(20), fault=["Laser"])
    _report(db_session, c, t2, ago(10), fault=["Laser"])
    assert len(_patterns(db_session, "Invented Model 820").patterns) == 1
    assert _patterns(db_session, "Invented Model 821").patterns == []
    r = client.patch(f"/instruments/{b}", json={"model": "Invented Model 821"})
    assert r.status_code == 200, r.text
    assert _patterns(db_session, "Invented Model 820").patterns == []
    [p] = _patterns(db_session, "Invented Model 821").patterns
    assert {u.serial_number for u in p.units} == {"TST-0822", "TST-0823"}


# Order within a model ---------------------------------------------------------------------------------


def test_pattern_order(client, db_session):
    a, b, c = (_unit(client, f"TST-090{i}", "Invented Model 900") for i in range(3))
    t = _template(client, "Invented Model 900")
    # Newest 10 days ago: Optics (3 units), then category Laser and part Lens (2 units), category before part.
    _report(db_session, a, t, ago(30), fault=["Laser", "Optics"], parts=[("Lens", "L-1", 1)])
    _report(db_session, b, t, ago(20), fault=["Optics"])
    _report(db_session, c, t, ago(10), fault=["Laser", "Optics"], parts=[("Lens", "L-1", 1)])
    # Newest 5 days ago, labels A to Z: Bulb before Fan.
    _report(db_session, a, t, ago(25), parts=[("Fan", None, 1), ("Bulb", None, 1)])
    _report(db_session, b, t, ago(5), parts=[("Fan", None, 1), ("Bulb", None, 1)])
    out = _patterns(db_session, "Invented Model 900")
    assert [p.label for p in out.patterns] == ["Bulb", "Fan", "Optics", "Laser", "Lens (L-1)"]


def test_unknown_model(db_session):
    with pytest.raises(NotFoundError):
        model_fault_patterns(db_session, uuid.uuid4(), TODAY)


# Home (AC-12 to AC-14) --------------------------------------------------------------------------------


def test_home_order_top_five_and_more(client, db_session):
    t = {}
    for n in range(7):
        model = f"Invented Model H{n}"
        a, b = _unit(client, f"TST-H{n}A", model), _unit(client, f"TST-H{n}B", model)
        t[n] = _template(client, model)
        _report(db_session, a, t[n], ago(60), fault=["Laser"])
        _report(db_session, b, t[n], ago(5 + 10 * n), fault=["Laser"])  # newest: 5, 15, 25, ... days ago
    c = _unit(client, "TST-H0C", "Invented Model H0")
    _report(db_session, c, t[0], ago(50), fault=["Laser"])
    db_session.expire_all()
    out = home_fault_patterns(db_session, TODAY)
    assert (out.min_units, out.window_days, out.new_days, out.total, out.more, len(out.items)) == (2, 90, 14, 7, 2, 5)
    assert [i.model_name for i in out.items] == [f"Invented Model H{n}" for n in range(5)]
    first = out.items[0]
    assert (first.key, first.kind, first.label, first.unit_count, first.repair_count, first.newest_date) == (
        "category:Laser", "fault_category", "Laser", 3, 3, ago(5)
    )
    assert first.model_id == _model_id(db_session, "Invented Model H0")
    assert [i.new for i in out.items] == [True, False, False, False, False]


def test_home_new_at_14_days_not_at_15(client, db_session):
    for n, days in ((1, 14), (2, 15)):
        model = f"Invented Model N{n}"
        a, b = _unit(client, f"TST-N{n}A", model), _unit(client, f"TST-N{n}B", model)
        t = _template(client, model)
        _report(db_session, a, t, ago(30), parts=[("Pump seal", "P-100", 1)])
        _report(db_session, b, t, ago(days), parts=[("Pump seal", "P-100", 1)])
    out = home_fault_patterns(db_session, TODAY)
    assert [(i.model_name, i.kind, i.label, i.new) for i in out.items] == [
        ("Invented Model N1", "part", "Pump seal (P-100)", True),
        ("Invented Model N2", "part", "Pump seal (P-100)", False),
    ]
    detail = model_fault_patterns(db_session, _model_id(db_session, "Invented Model N1"), TODAY)
    assert detail.patterns[0].new is True


def test_home_same_pattern_on_two_models_orders_by_model_name(client, db_session):
    for model in ("Invented Model Z", "Invented Model A"):
        a, b = _unit(client, f"TST-{model[-1]}1", model), _unit(client, f"TST-{model[-1]}2", model)
        t = _template(client, model)
        _report(db_session, a, t, ago(30), fault=["Laser"])
        _report(db_session, b, t, ago(20), fault=["Laser"])
    out = home_fault_patterns(db_session, TODAY)
    assert [i.model_name for i in out.items] == ["Invented Model A", "Invented Model Z"] and out.more == 0


def test_home_empty(client, db_session):
    out = home_fault_patterns(db_session, TODAY)
    assert (out.total, out.more, out.items) == (0, 0, [])
