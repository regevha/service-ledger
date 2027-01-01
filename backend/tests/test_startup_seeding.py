"""SEED_ON_STARTUP: the demo fleet and the six templates are seeded at API start only when it is on (the default).
Where it is off (the Azure apps), anything a person deleted or edited stays that way."""
from __future__ import annotations

from app import main
from app.config import Settings
from app.main import run_startup_seeds
from app.models import ReportTemplate, ReportType


def test_seeding_on_startup_is_on_by_default(monkeypatch):
    monkeypatch.delenv("SEED_ON_STARTUP", raising=False)
    assert Settings(_env_file=None).seed_on_startup is True


def test_seeding_on_startup_reads_the_environment(monkeypatch):
    monkeypatch.setenv("SEED_ON_STARTUP", "false")
    assert Settings(_env_file=None).seed_on_startup is False


def _record_calls(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "ensure_default_types", lambda db: calls.append("types"))
    monkeypatch.setattr(main, "ensure_default_makers", lambda db: calls.append("makers"))
    monkeypatch.setattr(main.seed_instruments, "seed", lambda db: calls.append("instruments"))
    monkeypatch.setattr(main.seed_templates, "seed", lambda db, **kwargs: calls.append("templates"))
    return calls


def test_both_seeds_run_when_seeding_is_on(monkeypatch):
    calls = _record_calls(monkeypatch)
    run_startup_seeds(object(), True)
    assert calls == ["types", "makers", "instruments", "templates"]


def test_neither_seed_runs_when_seeding_is_off_but_the_defaults_are_still_ensured(monkeypatch):
    calls = _record_calls(monkeypatch)
    run_startup_seeds(object(), False)
    assert calls == ["types", "makers"]


def _generic_repair(db):
    return (
        db.query(ReportTemplate)
        .filter(ReportTemplate.report_type == ReportType.repair, ReportTemplate.model.is_(None))
        .one_or_none()
    )


def test_a_deleted_template_stays_deleted_when_seeding_is_off_and_returns_when_it_is_on(seeded):
    template = _generic_repair(seeded)
    seeded.delete(template)
    seeded.commit()

    run_startup_seeds(seeded, False)
    assert _generic_repair(seeded) is None

    run_startup_seeds(seeded, True)
    assert _generic_repair(seeded) is not None


def test_an_edited_template_keeps_its_edit_when_seeding_is_off(seeded):
    template = _generic_repair(seeded)
    template.field_schema = {"fields": [{"name": "only_field", "type": "text", "unit": None, "notes": "edited"}]}
    seeded.commit()

    run_startup_seeds(seeded, False)
    seeded.expire_all()
    assert [f["name"] for f in _generic_repair(seeded).field_schema["fields"]] == ["only_field"]
