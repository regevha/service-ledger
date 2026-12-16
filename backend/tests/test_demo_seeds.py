"""The demo-report seeds (SL-177, AC-14): a second run adds nothing, and the instruments that get demo reports get an
invented lab manager, only where none is set. The fleet seed used by the tests sets none."""
from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app import models, seed_accuracy_demo, seed_demo_reports, seed_trend_demo
from app.config import get_settings

SEEDS = [seed_demo_reports, seed_trend_demo, seed_accuracy_demo]
NAMES = set(seed_demo_reports.DEMO_LAB_MANAGERS)


@pytest.fixture
def storage(monkeypatch, tmp_path):
    root = tmp_path / "attachments"
    monkeypatch.setattr(get_settings(), "attachment_storage_dir", str(root))
    for module in SEEDS:
        monkeypatch.setattr(module.settings, "attachment_storage_dir", str(root))
    return root


def counts(db) -> tuple[int, int, int]:
    return (
        db.scalar(select(func.count()).select_from(models.Report)),
        db.scalar(select(func.count()).select_from(models.Attachment)),
        db.scalar(select(func.count()).select_from(models.ExtractionJob)),
    )


def files(root) -> list:
    return sorted(p for p in root.rglob("*") if p.is_file())


def lab_managers(db) -> dict:
    """Instrument id -> lab manager, for every instrument."""
    db.expire_all()
    return {i.id: i.lab_manager for i in db.scalars(select(models.Instrument)).all()}


def instruments_with_reports(db) -> set:
    return set(db.scalars(select(models.Report.instrument_id).distinct()).all())


@pytest.mark.parametrize("module", SEEDS, ids=lambda m: m.__name__.rsplit(".", 1)[-1])
def test_a_second_run_adds_nothing(seeded, storage, module):
    module.seed(seeded)
    first, first_files, managers = counts(seeded), files(storage), lab_managers(seeded)
    assert first[0] > 0 and first[1] == first[0]

    module.seed(seeded)

    assert counts(seeded) == first
    assert files(storage) == first_files
    assert lab_managers(seeded) == managers


@pytest.mark.parametrize("module", SEEDS, ids=lambda m: m.__name__.rsplit(".", 1)[-1])
def test_the_instruments_with_demo_reports_get_a_lab_manager(seeded, storage, module):
    assert set(lab_managers(seeded).values()) == {None}

    module.seed(seeded)

    used = instruments_with_reports(seeded)
    managers = lab_managers(seeded)
    assert used and all(managers[i] in NAMES for i in used)
    assert all(manager is None for i, manager in managers.items() if i not in used)
    if len(used) > 1:
        assert {managers[i] for i in used} == NAMES


def test_a_lab_manager_already_set_is_kept(seeded, storage):
    aria = seeded.scalars(select(models.Instrument).where(models.Instrument.model == "FACSAria III")).one()
    aria.lab_manager = "Pat Example"
    seeded.commit()

    seed_demo_reports.seed(seeded)
    seed_trend_demo.seed(seeded)
    seed_accuracy_demo.seed(seeded)

    managers = lab_managers(seeded)
    assert managers[aria.id] == "Pat Example"
    assert all(managers[i] in NAMES for i in instruments_with_reports(seeded) if i != aria.id)


def test_the_seeds_find_each_others_reports_apart(seeded, storage):
    """All three put reports on the FACSAria III; each finds only its own, so running all twice adds nothing."""
    for module in SEEDS:
        module.seed(seeded)
    first = counts(seeded)

    for module in SEEDS:
        module.seed(seeded)

    assert counts(seeded) == first
    assert len(seed_demo_reports.seed(seeded)) == 3
    assert len(seed_trend_demo.seed(seeded)) == len(seed_trend_demo.TREND_POINTS)


def test_the_fleet_seed_sets_no_lab_manager(seeded):
    managers = lab_managers(seeded)
    assert managers and set(managers.values()) == {None}
