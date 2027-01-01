"""BookitLab reservations (docs/features/bookit-usage/DATA_MODEL.md)."""
import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

from .enums import _uuid_pk

if TYPE_CHECKING:
    from .instruments import Instrument


class BookitReservation(Base):
    """One reservation from a BookitLab usage export (BookitLab `ID`), so the app can show how much an
    instrument is used next to its repairs and downtime.

    Holds only the reservation columns the brief keeps (R-2): which asset, when, the status and the hours.
    The export's people, group, budget, remark and billing columns have no column here and are never stored
    (AC-09, R-3). Times are BookitLab's Israel wall-clock times, stored without a time zone (plan D-8).

    `asset_id` is the source of the match; `instrument_id` is a copy of it for fast joins, set from
    `instruments.bookit_asset_id` on upload and when a match is confirmed or cleared (plan D-6). Deleting an
    instrument sets it to NULL (the reservation becomes unmatched), and `Instrument` has no collection of
    reservations, so loading and deleting instruments are unchanged.
    """

    __tablename__ = "bookit_reservations"
    __table_args__ = (
        UniqueConstraint("bookit_id", name="uq_bookit_reservations_bookit_id"),
        CheckConstraint("end_at >= start_at", name="ck_bookit_reservations_end_after_start"),
        CheckConstraint("duration_hours >= 0", name="ck_bookit_reservations_duration_not_negative"),
        # Hours per month and booked hours in a downtime window, per instrument.
        Index("ix_bookit_reservations_instrument_start", "instrument_id", "start_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    # BookitLab's reservation `ID`: the upsert key (AC-02).
    bookit_id: Mapped[str] = mapped_column(String(64), nullable=False)
    # BookitLab's `Asset ID`, trimmed; matched against instruments.bookit_asset_id.
    asset_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    instrument_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("instruments.id", ondelete="SET NULL"), nullable=True
    )
    equipment_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    instrument_name: Mapped[str] = mapped_column(String(255), nullable=False)
    service_group: Mapped[str | None] = mapped_column(String(255), nullable=True)
    service_group_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=False), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=False), nullable=False)
    record_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    # As written in the export; counted or not by the not-counted statuses setting (R-4).
    status: Mapped[str] = mapped_column(String(64), nullable=False)
    # `Cancelled Before (hh:mm:ss)` as written; reference only.
    cancelled_before: Mapped[str | None] = mapped_column(String(32), nullable=True)
    usage_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_hours: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    # NULL when the cell is blank; decides whether a later upload updates the row (AC-02).
    last_modified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    instrument: Mapped["Instrument | None"] = relationship()
