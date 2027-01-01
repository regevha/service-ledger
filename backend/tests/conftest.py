"""Test fixtures.

Runs against a real Postgres database (service_ledger_test) rather than
an in-memory/sqlite substitute: the whole point of §5's JSONB design is
Postgres-specific behavior, which SQLite doesn't faithfully stand in for.
Tables are truncated between tests instead of using a rollback-per-test
transaction — simpler to reason about and avoids the SAVEPOINT bookkeeping
that pairing a session with an already-open connection transaction needs.
"""
from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg2://service_ledger:service_ledger_dev@localhost:5432/service_ledger_test",
)
# Under pytest-xdist every worker process gets its own database (service_ledger_test_gw0, _gw1, ...):
# the tests truncate tables between tests and create/drop the schema per session, which two workers
# sharing one database would break. Done here, before app.db reads DATABASE_URL below.
_xdist_worker = os.environ.get("PYTEST_XDIST_WORKER")
if _xdist_worker:
    _base_url = make_url(os.environ["DATABASE_URL"])
    _worker_db = f"{_base_url.database}_{_xdist_worker}"
    _admin = create_engine(_base_url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with _admin.connect() as _conn:
        if not _conn.execute(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": _worker_db}).scalar():
            _conn.execute(text(f'CREATE DATABASE "{_worker_db}"'))
    _admin.dispose()
    os.environ["DATABASE_URL"] = _base_url.set(database=_worker_db).render_as_string(hide_password=False)
# Force stub mode regardless of the developer's own backend/.env: these tests
# upload fake, non-PDF byte strings and assert exact hardcoded stub values
# (e.g. "No see events"), so a real Claude call here would both waste a
# credit and immediately fail on invalid PDF content. USE_LIVE_CLAUDE is only
# ever meant to be live for the running dev server, never for the test suite.
os.environ["USE_LIVE_CLAUDE"] = "false"
os.environ["USE_LOCAL_CODEX"] = "false"
os.environ["LOCAL_MODEL_LIVE_CALLS"] = "false"
# Same reason: stub extraction now reads the PDF's text by default, and these
# tests upload placeholder files and assert the invented demo values. The tests
# of the text reader (test_text_extraction.py) switch it on themselves.
os.environ["STUB_EXTRACT_FROM_TEXT"] = "false"

from app import seed_instruments, seed_templates  # noqa: E402
from app.db import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402

test_engine = create_engine(os.environ["DATABASE_URL"], future=True)
TestSessionLocal = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, future=True)


@pytest.fixture(scope="session", autouse=True)
def _schema():
    Base.metadata.create_all(bind=test_engine)
    yield
    Base.metadata.drop_all(bind=test_engine)


@pytest.fixture(autouse=True)
def _fresh_model_lists(monkeypatch):
    """Routing never starts a real Codex CLI for its model list in tests (the recommendation
    falls back to the configured model unless a test supplies a list), and the list cache does
    not carry over between tests."""
    from app.services import model_catalog

    model_catalog._codex_cache = None
    monkeypatch.setattr(model_catalog, "codex_models_cached", lambda: None)
    yield
    model_catalog._codex_cache = None


@pytest.fixture(autouse=True)
def _clean_tables():
    with test_engine.begin() as conn:
        for table in ("report_sources", "intake_files", "intake_messages", "intake_allow_entries", "intake_notification_opt_outs", "intake_unsubscribe_tokens", "intake_connection_health", "intake_polling_settings", "report_intake_settings", "translations", "extraction_jobs", "attachments", "reports", "report_templates", "instruments", "places", "instrument_models", "manufacturers", "instrument_types", "saved_report_filters", "search_model_calls", "field_alias_names", "field_alias_groups"):
            conn.execute(text(f"TRUNCATE TABLE {table} RESTART IDENTITY CASCADE"))
    yield


@pytest.fixture()
def db_session():
    session = TestSessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def seeded(db_session):
    seed_instruments.seed(db_session)
    seed_templates.seed(db_session)
    return db_session


@pytest.fixture()
def client(seeded):
    def _override_get_db():
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def run_worker():
    """classify/extract (§9) now only enqueue a `pending` ExtractionJob and
    return 202 (see app/worker.py) — the real work happens in
    `app.worker.process_one_job`, which in production runs in a loop inside a
    separate process (§3). Tests don't want a real background thread racing
    assertions against a sleep-based poll, so this fixture drives the same
    function synchronously and deterministically: call it right after hitting
    an endpoint that enqueues a job, and every currently-pending job is fully
    processed (classify, or extract, however many are queued) before it
    returns.
    """
    from app.worker import process_one_job

    def _run(max_jobs: int = 10) -> int:
        processed = 0
        with TestSessionLocal() as db:
            while processed < max_jobs and process_one_job(db):
                processed += 1
        return processed

    return _run
