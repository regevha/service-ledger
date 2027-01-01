"""Unit-level contract for trend data backed by immutable template snapshots."""

import uuid

import pytest

from app.models import Report, ReportTemplate, ReportType
from app.services.analytics.trends import trend_points, trendable_fields


def _report(field_type, unit, value):
    return Report(
        id=uuid.uuid4(),
        template_id=uuid.uuid4(),
        template_snapshot={
            "instrument_type": "flow_cytometer",
            "report_type": "repair",
            "model": None,
            "field_schema": {"fields": [{"name": "pressure", "type": field_type, "unit": unit}]},
        },
        extracted_fields={"pressure": value},
    )


@pytest.mark.parametrize("second_type,second_unit,second_value", [
    ("number", "kPa", 20),
    ("number", None, 20),
    ("number[detector]", "psi", {"detector": 20}),
])
def test_numeric_conflicts_do_not_produce_a_trend(second_type, second_unit, second_value):
    first = _report("number", "psi", 10)
    second = _report(second_type, second_unit, second_value)
    assert not trendable_fields([first, second])
    assert not trend_points([first, second], "pressure")
    assert [p.value for p in trend_points([first], "pressure")] == [10]


def test_text_revision_and_incorrect_numeric_shapes_do_not_contribute():
    old = _report("text", None, 10)
    new = _report("number", "psi", 20)
    wrong_shape = _report("number", "psi", {"detector": 30})
    assert [f.name for f in trendable_fields([old, new])] == ["pressure"]
    assert [p.value for p in trend_points([old, new, wrong_shape], "pressure")] == [20]


def test_report_uses_its_saved_type_units_and_fields_instead_of_the_live_template():
    report = _report("text", "psi", "outside range")
    report.template = ReportTemplate(
        id=report.template_id,
        instrument_type="flow_cytometer",
        model="Updated model",
        report_type=ReportType.installation_upgrade,
        field_schema={"fields": [{"name": "pressure", "type": "number", "unit": "kPa"}]},
    )

    saved = report.applied_template
    assert saved is not None
    assert saved.id == report.template_id
    assert saved.report_type == ReportType.repair
    assert saved.model is None
    assert saved.field_schema == {"fields": [{"name": "pressure", "type": "text", "unit": "psi"}]}
    assert report.extracted_fields == {"pressure": "outside range"}
