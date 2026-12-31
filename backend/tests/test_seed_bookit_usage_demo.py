"""The BookitLab usage demo seed (SL-236): a second run adds nothing, the reservations per asset and status, the
matches, the repairs, and no person data. Invented values only."""
from __future__ import annotations

from collections import Counter

import pytest
from sqlalchemy import func, select

from app import models
from app import seed_bookit_usage_demo as demo_seed
from app.config import get_settings
from app.services.downtime import report_downtime


@pytest.fixture
def storage(monkeypatch, tmp_path):
    root = tmp_path / "attachments"
    monkeypatch.setattr(get_settings(), "attachment_storage_dir", str(root))
    monkeypatch.setattr(demo_seed.settings, "attachment_storage_dir", str(root))
    return root


TABLES = (models.Instrument, models.InstrumentModel, models.BookitReservation, models.Report, models.Attachment,
          models.ExtractionJob)


def counts(db) -> tuple[int, ...]:
    return tuple(db.scalar(select(func.count()).select_from(table)) for table in TABLES)


def files(root) -> list:
    return sorted(p for p in root.rglob("*") if p.is_file())


def unit(db, serial_number: str) -> models.Instrument:
    return db.scalars(select(models.Instrument).where(models.Instrument.serial_number == serial_number)).one()


@pytest.fixture
def demo(seeded, storage):
    demo_seed.seed(seeded)
    return seeded


def test_a_second_run_adds_nothing(seeded, storage):
    before = counts(seeded)
    reservations, reports = demo_seed.seed(seeded)
    first, first_files = counts(seeded), files(storage)
    assert (len(reservations), len(reports)) == (51, 5)
    assert first == (before[0] + 3, before[1] + 1, before[2] + 51, before[3] + 5, before[4] + 5, before[5] + 10)
    assert len(first_files) == 5

    again_reservations, again_reports = demo_seed.seed(seeded)

    assert counts(seeded) == first
    assert files(storage) == first_files
    assert {r.id for r in again_reservations} == {r.id for r in reservations}
    assert {r.id for r in again_reports} == {r.id for r in reports}


def test_without_the_templates_it_adds_nothing(db_session, storage):
    assert demo_seed.seed(db_session) == ([], [])
    assert counts(db_session) == (0,) * len(TABLES)


def test_the_reservations_per_asset_and_status(demo):
    rows = demo.scalars(select(models.BookitReservation)).all()
    assert Counter((r.asset_id, r.status) for r in rows) == {
        ("TST-A001", "Completed"): 12, ("TST-A001", "Approved"): 6, ("TST-A001", "Cancelled"): 3,
        ("TST-A001", "No Show"): 3,
        ("TST-A002", "Completed"): 12, ("TST-A002", "Approved"): 6, ("TST-A002", "Cancelled"): 3,
        ("TST-A002", "No Show"): 3,
        ("TST-A099", "Completed"): 2, ("TST-A099", "Cancelled"): 1,
    }
    # About six months: June to November 2026, every month on both matched assets.
    assert {(r.asset_id, r.start_at.month) for r in rows if r.asset_id != "TST-A099"} == {
        (a, m) for a in ("TST-A001", "TST-A002") for m in range(6, 12)}
    assert all(r.end_at >= r.start_at and r.duration_hours >= 0 for r in rows)
    assert all(r.start_at.tzinfo is None for r in rows)


def test_the_matches_and_the_unmatched_asset(demo):
    u1, u2, u3 = (unit(demo, s) for s in demo_seed.INSTRUMENTS)
    assert (u1.bookit_asset_id, u2.bookit_asset_id, u3.bookit_asset_id) == ("TST-A001", "TST-A002", None)
    by_asset = {(r.asset_id, r.instrument_id) for r in demo.scalars(select(models.BookitReservation))}
    assert by_asset == {("TST-A001", u1.id), ("TST-A002", u2.id), ("TST-A099", None)}
    record = demo.scalars(select(models.InstrumentModel).where(models.InstrumentModel.name == demo_seed.MODEL)).one()
    assert record.manufacturer == demo_seed.MAKER
    assert {u1.model_id, u2.model_id, u3.model_id} == {record.id}


def test_the_repairs(demo):
    units = {s: unit(demo, s) for s in demo_seed.INSTRUMENTS}
    reports = demo.scalars(select(models.Report).where(models.Report.instrument_id.in_([u.id for u in units.values()]))).all()
    assert len(reports) == 5
    assert all(r.status == models.ReportStatus.finalized and r.finalized_at is not None for r in reports)
    assert all((r.template_snapshot or {}).get("report_type") == "repair" for r in reports)
    assert all(report_downtime(r) is not None for r in reports)
    # At least three on matched instruments inside the covered months, so repairs per 100 hours shows.
    matched = [r for r in reports if r.instrument_id in (units["TST-U001"].id, units["TST-U002"].id)]
    assert len(matched) >= 3 and all(6 <= r.report_date.month <= 11 for r in matched)
    # One on TST-U001 whose downtime overlaps its bookings.
    bookings = demo.scalars(select(models.BookitReservation).where(
        models.BookitReservation.instrument_id == units["TST-U001"].id)).all()
    assert any(
        r.instrument_id == units["TST-U001"].id
        and any(r.fault_noticed_date <= b.start_at.date() <= r.report_date for b in bookings)
        for r in reports
    )


def test_no_person_group_budget_or_remark_is_seeded(demo):
    units = [unit(demo, s) for s in demo_seed.INSTRUMENTS]
    assert all(u.lab_manager is None and u.distributor is None for u in units)
    reports = demo.scalars(select(models.Report).where(models.Report.instrument_id.in_([u.id for u in units]))).all()
    assert all(r.technician_name is None and r.issuer is None for r in reports)
    rows = demo.scalars(select(models.BookitReservation)).all()
    assert all(r.service_group is None and r.service_group_id is None for r in rows)
    assert all(r.instrument_name.startswith("Invented ") for r in rows)
    assert all(r.asset_id.startswith("TST-") and r.bookit_id.startswith("TST-") for r in rows)
