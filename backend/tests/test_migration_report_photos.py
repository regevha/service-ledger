"""report_photos (SL-163): the migration round trip, the database cascade, the photo order and R-7."""
import os
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url

from app.models import Report, ReportPhoto, ReportStatus
from app.services.storage_paths import storage_root

BACKEND = Path(__file__).resolve().parents[1]
COLUMNS = {"id", "report_id", "file_path", "thumbnail_path", "caption", "width", "height", "size_bytes",
           "server_blurred", "created_at"}
# R-7: nothing about where a photo came from is stored.
FORBIDDEN = ("filename", "file_name", "original", "content_type", "mime", "exif", "metadata", "device",
             "uploader", "uploaded_by", "user", "sha", "hash")


def _photo(report_id, created_at=None, photo_id=None) -> ReportPhoto:
    name = uuid.uuid4()
    photo = ReportPhoto(id=photo_id or uuid.uuid4(), report_id=report_id, width=1600, height=1200, size_bytes=1000,
                        stored_path=f"{report_id}/photos/{name}.jpg",
                        stored_thumbnail_path=f"{report_id}/photos/{name}.thumb.jpg")
    if created_at is not None:
        photo.created_at = created_at
    return photo


def _report(db_session) -> Report:
    report = Report(status=ReportStatus.draft, extracted_fields={})
    db_session.add(report)
    db_session.flush()
    return report


def test_deleting_a_report_deletes_its_photos_in_the_database(db_session):
    report, other = _report(db_session), _report(db_session)
    db_session.add_all([_photo(report.id), _photo(report.id), _photo(other.id)])
    db_session.commit()
    report_id, other_id = report.id, other.id
    db_session.expunge_all()
    # Plain SQL, so only the foreign key can remove the photo rows.
    db_session.execute(text("DELETE FROM reports WHERE id = :id"), {"id": report_id})
    db_session.commit()
    owners = db_session.scalars(select(ReportPhoto.report_id)).all()
    assert owners == [other_id]


def test_deleting_a_report_through_the_orm_deletes_its_photos(db_session):
    report = _report(db_session)
    db_session.add_all([_photo(report.id), _photo(report.id)])
    db_session.commit()
    # Loaded photos are deleted by the ORM; photos not loaded are left to ON DELETE CASCADE.
    loaded = db_session.get(Report, report.id)
    assert len(loaded.photos) == 2
    db_session.delete(loaded)
    db_session.commit()
    unloaded_id = _report(db_session).id
    db_session.add(_photo(unloaded_id))
    db_session.commit()
    db_session.expunge_all()
    db_session.delete(db_session.get(Report, unloaded_id))
    db_session.commit()
    assert db_session.scalar(select(ReportPhoto.id)) is None


def test_report_photos_are_oldest_first_with_the_id_breaking_a_tie(db_session):
    report = _report(db_session)
    start = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
    later = _photo(report.id, start + timedelta(minutes=5))
    tie_high = _photo(report.id, start, uuid.UUID("ffffffff-0000-4000-8000-000000000000"))
    tie_low = _photo(report.id, start, uuid.UUID("00000000-0000-4000-8000-000000000000"))
    expected = [tie_low.id, tie_high.id, later.id]
    report_id = report.id
    db_session.add_all([later, tie_high, tie_low])
    db_session.commit()
    db_session.expunge_all()
    photos = db_session.get(Report, report_id).photos
    assert [p.id for p in photos] == expected
    assert all(p.server_blurred is False for p in photos)


def test_photo_paths_are_stored_relative_to_the_storage_root(db_session):
    report = _report(db_session)
    photo = _photo(report.id)
    photo.file_path = str(storage_root() / str(report.id) / "photos" / "a.jpg")
    photo.thumbnail_path = str(storage_root() / str(report.id) / "photos" / "a.thumb.jpg")
    db_session.add(photo)
    db_session.commit()
    row = db_session.execute(text("SELECT file_path, thumbnail_path FROM report_photos")).one()
    assert row.file_path == f"{report.id}/photos/a.jpg"
    assert row.thumbnail_path == f"{report.id}/photos/a.thumb.jpg"
    assert photo.file_path == str(storage_root() / f"{report.id}/photos/a.jpg")


def test_report_photos_store_no_file_name_or_metadata(db_session):
    columns = {c["name"] for c in inspect(db_session.get_bind()).get_columns("report_photos")}
    assert columns == COLUMNS
    assert not [c for c in columns if any(word in c for word in FORBIDDEN)]


def _alembic(url, *args):
    result = subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND,
                            env={**os.environ, "DATABASE_URL": url}, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_report_photos_migration_round_trip():
    base = make_url(os.environ["DATABASE_URL"])
    name = f"sl_photos_{uuid.uuid4().hex[:8]}"
    admin = create_engine(base.set(database="postgres"), isolation_level="AUTOCOMMIT")
    engine = None
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    # Keep Unix socket path slashes literal (see test_migration_email_intake.py).
    url = base.set(database=name, query={}).render_as_string(hide_password=False)
    if base.query:
        url += "?" + urlencode(base.query, doseq=True, safe="/")
    try:
        _alembic(url, "upgrade", "0030_job_worker_id")
        engine = create_engine(url)
        # An existing report survives both directions unchanged.
        report_id = uuid.uuid4()
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO reports (id, status, extracted_fields) VALUES (:id, 'draft', '{}')"),
                         {"id": report_id})
        for _ in range(2):
            _alembic(url, "upgrade", "0031_report_photos")
            assert {c["name"] for c in inspect(engine).get_columns("report_photos")} == COLUMNS
            indexes = {i["name"]: i["column_names"] for i in inspect(engine).get_indexes("report_photos")}
            assert indexes == {"ix_report_photos_report_id_created_at": ["report_id", "created_at"]}
            with engine.begin() as conn:
                conn.execute(text("INSERT INTO report_photos (id, report_id, file_path, thumbnail_path, width, "
                                  "height, size_bytes) VALUES (:id, :report, 'a.jpg', 'a.thumb.jpg', 1, 1, 1)"),
                             {"id": uuid.uuid4(), "report": report_id})
            with engine.connect() as conn:
                assert conn.execute(text("SELECT server_blurred FROM report_photos")).scalar_one() is False
            _alembic(url, "downgrade", "0030_job_worker_id")
            assert "report_photos" not in inspect(engine).get_table_names()
            with engine.connect() as conn:
                assert conn.execute(text("SELECT id FROM reports")).scalar_one() == report_id
        _alembic(url, "upgrade", "0031_report_photos")
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO report_photos (id, report_id, file_path, thumbnail_path, width, "
                              "height, size_bytes) VALUES (:id, :report, 'a.jpg', 'a.thumb.jpg', 1, 1, 1)"),
                         {"id": uuid.uuid4(), "report": report_id})
            conn.execute(text("DELETE FROM reports WHERE id = :id"), {"id": report_id})
        with engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM report_photos")).scalar_one() == 0
    finally:
        if engine is not None:
            engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()
