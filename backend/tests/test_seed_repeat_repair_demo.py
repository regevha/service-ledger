"""The repeat repair demo seed (SL-209, AC-23): a second run adds nothing, and the engine shows each of the four
states on the seeded instruments. Invented data only: no lab manager, technician, issuer or distributor."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app import models, seed_repeat_repair_demo
from app.config import get_settings
from app.services import repeat_repairs

WINDOW = 365  # Settings.repeat_repair_window_days default
NEWEST = max(r.report_date for _, repairs in seed_repeat_repair_demo.INSTRUMENTS.values() for r in repairs)
TODAY = NEWEST + timedelta(days=5)


@pytest.fixture
def storage(monkeypatch, tmp_path):
    root = tmp_path / "attachments"
    monkeypatch.setattr(get_settings(), "attachment_storage_dir", str(root))
    monkeypatch.setattr(seed_repeat_repair_demo.settings, "attachment_storage_dir", str(root))
    return root


def counts(db) -> tuple[int, ...]:
    return tuple(
        db.scalar(select(func.count()).select_from(table))
        for table in (models.Instrument, models.InstrumentModel, models.Report, models.Attachment, models.ExtractionJob)
    )


def files(root) -> list:
    return sorted(p for p in root.rglob("*") if p.is_file())


def unit(db, serial_number: str) -> models.Instrument:
    return db.scalars(select(models.Instrument).where(models.Instrument.serial_number == serial_number)).one()


@pytest.fixture
def demo(seeded, storage):
    seed_repeat_repair_demo.seed(seeded)
    return seeded


def test_a_second_run_adds_nothing(seeded, storage):
    before = counts(seeded)
    rows = seed_repeat_repair_demo.seed(seeded)
    first, first_files = counts(seeded), files(storage)
    assert len(rows) == 8
    assert first[0] == before[0] + 4 and first[1] == before[1] + 1  # four instruments, one model
    assert first[2] == before[2] + 8 and first[3] == before[3] + 8 and first[4] == before[4] + 16
    assert len(first_files) == 8

    again = seed_repeat_repair_demo.seed(seeded)

    assert counts(seeded) == first
    assert files(storage) == first_files
    assert {r.id for r in again} == {r.id for r in rows}


def test_without_the_templates_it_adds_nothing(db_session, storage):
    assert seed_repeat_repair_demo.seed(db_session) == []
    assert counts(db_session) == (0, 0, 0, 0, 0)


def test_the_seeded_rows_are_finalized_repairs_on_the_invented_model(demo):
    record = demo.scalars(select(models.InstrumentModel).where(models.InstrumentModel.name == seed_repeat_repair_demo.MODEL)).one()
    assert record.manufacturer == seed_repeat_repair_demo.MAKER
    units = [unit(demo, s) for s in seed_repeat_repair_demo.INSTRUMENTS]
    assert all(u.model_id == record.id for u in units)
    reports = demo.scalars(select(models.Report).where(models.Report.instrument_id.in_([u.id for u in units]))).all()
    assert len(reports) == 8
    assert all(r.status == models.ReportStatus.finalized and r.finalized_at is not None for r in reports)
    assert all((r.template_snapshot or {}).get("report_type") == "repair" for r in reports)


def test_tst_r001_is_one_repeat_by_category(demo):
    out = repeat_repairs.instrument_repeat_repairs(demo, unit(demo, "TST-R001").id, WINDOW, TODAY)
    assert out.could_not_compare == []
    [pair] = out.repeats
    assert pair.days_between == 50
    assert [(m.kind, m.fault_category) for m in pair.matched] == [("fault_category", "fluidics")]


def test_tst_r002_is_one_repeat_by_part_only(demo):
    out = repeat_repairs.instrument_repeat_repairs(demo, unit(demo, "TST-R002").id, WINDOW, TODAY)
    assert out.could_not_compare == []
    [pair] = out.repeats
    assert [(m.kind, m.part_number) for m in pair.matched] == [("part", seed_repeat_repair_demo.PART["part_number"])]
    assert pair.later_start_from == "fault_noticed"
    assert pair.later_start_date < pair.later_date


def test_tst_r003_is_outside_the_window(demo):
    out = repeat_repairs.instrument_repeat_repairs(demo, unit(demo, "TST-R003").id, WINDOW, TODAY)
    assert out.repeats == [] and out.could_not_compare == []
    assert out.repairs_checked == 2


def test_tst_r004_could_not_compare_missing_earlier(demo):
    out = repeat_repairs.instrument_repeat_repairs(demo, unit(demo, "TST-R004").id, WINDOW, TODAY)
    assert out.repeats == []
    [item] = out.could_not_compare
    assert item.missing == "earlier" and item.days_between == 30
    assert out.not_checked.nothing_to_compare == 1


def test_the_model_figures(demo):
    model_id = unit(demo, "TST-R001").model_id
    out = repeat_repairs.model_repeat_repairs(demo, model_id, WINDOW, TODAY)
    assert (out.repairs, out.repairs_checked, out.repeat_count) == (8, 7, 2)
    assert (out.not_checked.without_date, out.not_checked.nothing_to_compare) == (0, 1)
    assert out.could_not_compare == 1
    assert out.enough_data and out.share == round(2 / 7, 4)
    assert {u.serial_number: u.repeat_count for u in out.units} == {"TST-R001": 1, "TST-R002": 1, "TST-R003": 0, "TST-R004": 0}


def test_the_report_lines(demo):
    out = repeat_repairs.instrument_repeat_repairs(demo, unit(demo, "TST-R001").id, WINDOW, TODAY)
    [pair] = out.repeats
    later = repeat_repairs.report_repeat_repair(demo, pair.later_report_id, WINDOW, TODAY)
    earlier = repeat_repairs.report_repeat_repair(demo, pair.earlier_report_id, WINDOW, TODAY)
    assert later.repeat_of is not None and later.repeat_of.report_id == pair.earlier_report_id
    assert [link.report_id for link in earlier.followed_by] == [pair.later_report_id]


def test_home_on_the_run_day_lists_the_two_repeats(demo):
    today = datetime.now(timezone.utc).date()
    out = repeat_repairs.home_repeat_repairs(demo, WINDOW, today)
    assert out.total == 2 and out.more == 0
    assert sorted(item.serial_number for item in out.items) == ["TST-R001", "TST-R002"]


def test_home_31_days_later_lists_nothing(demo):
    today = datetime.now(timezone.utc).date() + timedelta(days=repeat_repairs.HOME_DAYS + 1)
    assert repeat_repairs.home_repeat_repairs(demo, WINDOW, today).total == 0


def test_no_person_vendor_or_issuer_is_seeded(demo):
    units = [unit(demo, s) for s in seed_repeat_repair_demo.INSTRUMENTS]
    assert all(u.lab_manager is None and u.distributor is None for u in units)
    reports = demo.scalars(select(models.Report).where(models.Report.instrument_id.in_([u.id for u in units]))).all()
    assert all(r.technician_name is None and r.issuer is None for r in reports)
