"""Photos added to a report (docs/features/report-photos/DATA_MODEL.md)."""
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base
from app.services.storage_paths import to_absolute, to_stored

from .enums import _uuid_pk

if TYPE_CHECKING:
    from .reports import Report


class ReportPhoto(Base):
    """One photo on one report: the stored image (faces blurred, no metadata) and its thumbnail.

    Deliberately holds nothing about where the photo came from (R-7): no original file name, no client
    content type, no EXIF or device data, no original size, no uploader, no hash. A photo belongs to
    exactly one report, and the foreign key cascades, so deleting a report deletes its photo rows in the
    database; the files go with the report's folder (services/report_deletion.py, `remove_report_files`).
    """

    __tablename__ = "report_photos"
    __table_args__ = (
        # The photo strip of one report, in order, and the grouped photo_count. It also serves every
        # lookup by report_id alone (the leading column), including the cascade on delete, so report_id
        # has no index of its own.
        Index("ix_report_photos_report_id_created_at", "report_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    report_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("reports.id", ondelete="CASCADE"), nullable=False
    )
    # Paths inside the storage root ("<report id>/photos/<uuid>.jpg"), the same rule as
    # attachments.file_path, so the database survives a move of the storage. Code reads and writes
    # `file_path` and `thumbnail_path` below, which are full paths.
    stored_path: Mapped[str] = mapped_column("file_path", String, nullable=False)
    stored_thumbnail_path: Mapped[str] = mapped_column("thumbnail_path", String, nullable=False)
    # Already scrubbed by services/privacy.scrub_text (AC-04).
    caption: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # The stored photo, after the server pipeline. size_bytes is for logs and the limit, never shown.
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    # True when the server found a face the browser missed (AC-14). The server stopped checking for faces on
    # Jan 1 2027 (SL-242), so new photos store false; kept for the photos stored before.
    server_blurred: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    # Also the order of the photos on the report (AC-07).
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    report: Mapped["Report"] = relationship(back_populates="photos")

    @property
    def file_path(self) -> str:
        """The full path of the stored photo: the stored path joined to the storage root."""
        return to_absolute(self.stored_path)

    @file_path.setter
    def file_path(self, value: str) -> None:
        self.stored_path = to_stored(value)

    @property
    def thumbnail_path(self) -> str:
        """The full path of the thumbnail: the stored path joined to the storage root."""
        return to_absolute(self.stored_thumbnail_path)

    @thumbnail_path.setter
    def thumbnail_path(self, value: str) -> None:
        self.stored_thumbnail_path = to_stored(value)
