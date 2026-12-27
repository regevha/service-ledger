"""Template fields the model infers (`inferred_by_model`, `accept_level`, #645):
API round trip and validation, the seed, and the functions of the data
migration (the database round trip is in test_migration_inferred_by_model.py)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from app import seed_templates

MIGRATION = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0033_inferred_by_model.py"
INFERRED_KEYS = ("inferred_by_model", "accept_level", "filled_by_person")


def _load_migration():
    spec = importlib.util.spec_from_file_location("m0033", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _create(client, model, **field):
    return client.post(
        "/report-templates",
        json={"report_type": "repair", "model": model, "fields": [{"name": "outcome", "type": "text", **field}]},
    )


def test_create_keeps_the_new_keys_only_when_set(client):
    resp = client.post(
        "/report-templates",
        json={
            "report_type": "repair",
            "model": "Inferred-1",
            "fields": [
                {"name": "summary", "type": "text", "inferred_by_model": False, "accept_level": None},
                {"name": "cause", "type": "text", "inferred_by_model": True},
                {"name": "category", "type": "text", "inferred_by_model": True, "accept_level": 0.6},
                {"name": "severity", "type": "text", "inferred_by_model": True, "accept_level": 1},
            ],
        },
    )
    assert resp.status_code == 201, resp.text
    summary, cause, category, severity = resp.json()["field_schema"]["fields"]
    assert not set(INFERRED_KEYS) & set(summary)
    assert cause["inferred_by_model"] is True and "accept_level" not in cause
    assert category["inferred_by_model"] is True and category["accept_level"] == 0.6
    assert severity["accept_level"] == 1


def test_update_can_set_and_clear(client):
    created = _create(client, "Inferred-2").json()
    url = f"/report-templates/{created['id']}"
    on = client.patch(
        url, json={"fields": [{"name": "outcome", "type": "text", "inferred_by_model": True, "accept_level": 0.55}]}
    )
    assert on.json()["field_schema"]["fields"][0]["accept_level"] == 0.55
    off = client.patch(url, json={"fields": [{"name": "outcome", "type": "text"}]})
    assert not set(INFERRED_KEYS) & set(off.json()["field_schema"]["fields"][0])


@pytest.mark.parametrize(
    "field",
    [
        {"inferred_by_model": True, "filled_by_person": True},
        {"accept_level": 0.6},
        {"filled_by_person": True, "accept_level": 0.6},
        {"inferred_by_model": True, "accept_level": 0},
        {"inferred_by_model": True, "accept_level": -0.1},
        {"inferred_by_model": True, "accept_level": 1.01},
        {"inferred_by_model": True, "accept_level": 60},
    ],
)
def test_invalid_combinations_are_rejected_on_create_and_update(client, field):
    assert _create(client, "Inferred-3", **field).status_code == 422
    created = _create(client, "Inferred-4").json()
    resp = client.patch(
        f"/report-templates/{created['id']}", json={"fields": [{"name": "outcome", "type": "text", **field}]}
    )
    assert resp.status_code == 422


def test_seed_infers_fault_category_and_leaves_other_fields_alone():
    inferred = []
    for report_type, _model, fields in seed_templates.TEMPLATE_ROWS:
        for field in fields:
            if field["name"] == "fault_category":
                assert report_type.value == "repair"
                assert field["inferred_by_model"] is True and field["accept_level"] == 0.6
                assert "filled_by_person" not in field
                inferred.append(field)
            else:
                assert "inferred_by_model" not in field and "accept_level" not in field, field["name"]
    assert len(inferred) == 2


def test_migration_changes_only_a_person_filled_fault_category():
    m = _load_migration()
    before = {"name": "fault_category", "type": "enum[]", "notes": "n", "filled_by_person": True}
    after = m._infer(dict(before))
    assert after == {"name": "fault_category", "type": "enum[]", "notes": "n",
                     "inferred_by_model": True, "accept_level": 0.6}
    assert m._restore(dict(after)) == before
    for untouched in (
        {"name": "serial_number", "type": "text", "filled_by_person": True},
        {"name": "fault_category", "type": "enum[]"},
    ):
        assert m._infer(dict(untouched)) == untouched
    for untouched in (
        {"name": "fault_category", "inferred_by_model": True},
        {"name": "fault_category", "inferred_by_model": True, "accept_level": 0.8},
        {"name": "root_cause", "inferred_by_model": True, "accept_level": 0.6},
    ):
        assert m._restore(dict(untouched)) == untouched
    assert m._changed_schema(None, m._infer) is None
    assert m._changed_schema({"fields": "x"}, m._infer) is None
