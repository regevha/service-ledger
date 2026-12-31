"""The BookitLab usage models (SL-236, AC-04, AC-05, AC-09): the unique asset ID, the reservation constraints, the
foreign key's ON DELETE SET NULL, and no column for the export's people, group, budget, remark or billing data."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError

from app import models
from app.models import BookitReservation, Instrument


def instrument(db, serial: str, asset_id: str | None = None) -> Instrument:
    unit = Instrument(name=f"Unit {serial}", model="Invented Model Z", serial_number=serial, bookit_asset_id=asset_id)
    db.add(unit)
    db.flush()
    return unit


def reservation(bookit_id: str = "TST-B001", **overrides) -> BookitReservation:
    values = dict(
        bookit_id=bookit_id,
        asset_id="TST-A001",
        instrument_name="Invented Unit",
        start_at=datetime(2026, 6, 1, 9, 0),
        end_at=datetime(2026, 6, 1, 11, 30),
        status="Completed",
        duration_hours=Decimal("2.50"),
    )
    values.update(overrides)
    return BookitReservation(**values)


def test_two_instruments_cannot_share_an_asset_id(db_session):
    instrument(db_session, "TST-M001", "TST-A001")
    with pytest.raises(IntegrityError, match="uq_instruments_bookit_asset_id"):
        instrument(db_session, "TST-M002", "TST-A001")
    db_session.rollback()


def test_many_instruments_without_an_asset_id_are_fine(db_session):
    instrument(db_session, "TST-M001")
    instrument(db_session, "TST-M002")
    db_session.commit()
    assert db_session.scalars(select(Instrument.bookit_asset_id)).all() == [None, None]


def test_a_reservation_round_trips_with_wall_clock_times(db_session):
    unit = instrument(db_session, "TST-M001", "TST-A001")
    db_session.add(reservation(instrument_id=unit.id))
    db_session.commit()
    db_session.expire_all()
    row = db_session.scalars(select(BookitReservation)).one()
    assert row.start_at == datetime(2026, 6, 1, 9, 0) and row.start_at.tzinfo is None
    assert row.duration_hours == Decimal("2.50")
    assert row.instrument.serial_number == "TST-M001"
    assert row.created_at is not None and row.updated_at is not None


def test_the_bookit_id_is_unique(db_session):
    db_session.add_all([reservation("TST-B001"), reservation("TST-B001")])
    with pytest.raises(IntegrityError, match="uq_bookit_reservations_bookit_id"):
        db_session.flush()
    db_session.rollback()


def test_deleting_an_instrument_leaves_its_reservations_unmatched(db_session):
    unit = instrument(db_session, "TST-M001", "TST-A001")
    db_session.add(reservation(instrument_id=unit.id))
    db_session.commit()
    db_session.delete(unit)
    db_session.commit()
    db_session.expire_all()
    row = db_session.scalars(select(BookitReservation)).one()
    assert row.instrument_id is None and row.asset_id == "TST-A001"


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"end_at": datetime(2026, 6, 1, 8, 59)}, "ck_bookit_reservations_end_after_start"),
        ({"duration_hours": Decimal("-0.01")}, "ck_bookit_reservations_duration_not_negative"),
    ],
)
def test_the_check_constraints_refuse_bad_rows(db_session, overrides, constraint):
    db_session.add(reservation(**overrides))
    with pytest.raises(IntegrityError, match=constraint):
        db_session.flush()
    db_session.rollback()


def test_zero_hours_and_end_equal_to_start_are_allowed(db_session):
    db_session.add(reservation(end_at=datetime(2026, 6, 1, 9, 0), duration_hours=Decimal(0)))
    db_session.commit()
    assert db_session.scalars(select(BookitReservation)).one().duration_hours == 0


def test_no_column_for_dropped_export_data():
    columns = set(BookitReservation.__table__.columns.keys())
    assert columns == {
        "id", "bookit_id", "asset_id", "instrument_id", "equipment_id", "instrument_name", "service_group",
        "service_group_id", "start_at", "end_at", "record_date", "status", "cancelled_before", "usage_count",
        "duration_hours", "last_modified_at", "created_at", "updated_at",
    }
    for word in ("booked", "user", "ad_group", "budget", "remark", "acc", "expert", "contact"):
        assert not [c for c in columns if word in c], word


def test_instrument_has_no_collection_of_reservations():
    assert not [r for r in inspect(Instrument).relationships if r.mapper.class_ is BookitReservation]
    assert models.BookitReservation is BookitReservation
    assert BookitReservation.__table__.c.id.primary_key
