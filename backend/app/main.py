import logging
import tempfile
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import schemas, seed_instruments, seed_templates
from app.config import get_settings
from app.db import SessionLocal
from app.debug_claude_log import announce_debug_log
from app.frontend_static import mount_frontend
from app.request_trace import RequestTraceMiddleware
from app.routers import (
    accuracy,
    analytics,
    attachments,
    bookit_usage,
    email_intake,
    email_unsubscribe,
    field_aliases,
    home,
    instrument_models,
    instrument_types,
    instruments,
    manufacturers,
    model_provider,
    places,
    repeat_repairs,
    report_photos,
    report_templates,
    reports,
    saved_filters,
    translations,
    worker_status,
)
from app.services.domain_errors import ConflictError, InvalidError, NotFoundError
from app.services.instrument_types import ensure_default_types
from app.services.manufacturers import ensure_default_makers
from app.services.places import PlaceTextError
from app.shared_password import SharedPasswordMiddleware
from app.trace import configure_logging


def run_startup_seeds(db: Session, seed_demo_data: bool) -> None:
    """The default instrument types and makers are part of how the app works, so they are always ensured. The
    demo fleet and the six templates are seeded only when SEED_ON_STARTUP is on (see config.py): where it is
    off, anything a person deleted or edited stays that way."""
    ensure_default_types(db)
    ensure_default_makers(db)
    if seed_demo_data:
        seed_instruments.seed(db)
        seed_templates.seed(db, prune_obsolete=False)
    else:
        logger.info("SEED_ON_STARTUP is off: the demo instruments and templates were not seeded.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Convenience for a fresh dev database: seed the fixed instrument fleet
    # (§1) and the six report_templates rows (§5) if they're not there yet.
    # Idempotent — safe to run on every startup.
    announce_debug_log()
    if (warning := get_settings().stub_mode_warning):
        logger.warning(warning)
    with SessionLocal() as db:
        run_startup_seeds(db, get_settings().seed_on_startup)
    yield


configure_logging("api")

app = FastAPI(
    title="ServiceLedger API",
    description="Implements the API surface in SL-ARCH-001 §9 — see the architecture spec for the full design rationale.",
    version="0.1.0",
    lifespan=lifespan,
)

# Development: the Vite server (another port) and file:// pages call this API, so
# every origin is allowed. Deployed (FRONTEND_DIST_DIR set): the API serves the page
# itself, so the browser sees one origin and no cross-origin access is granted
# unless CORS_ALLOWED_ORIGINS lists it (see Settings.cors_origins).
CORS_ORIGINS = get_settings().cors_origins

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Total-Count", "X-Held-Preview-Key"],
)

# Added after CORS, so it is the outermost layer: nothing, not even a preflight
# or an error page, is answered before the password check. Health probes
# and the configured token-based receipt confirmation route are exceptions.
app.add_middleware(SharedPasswordMiddleware)
# Outermost of all: every request gets an id and a log line, including a refused one.
app.add_middleware(RequestTraceMiddleware)

logger = logging.getLogger("app.main")


@app.exception_handler(PlaceTextError)
async def place_text_error(request: Request, exc: PlaceTextError) -> JSONResponse:
    """An institution and room that cannot name one place (see services/places.py):
    the edit is refused, with the reason in plain words."""
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(NotFoundError)
async def not_found_error(request: Request, exc: NotFoundError) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(ConflictError)
async def conflict_error(request: Request, exc: ConflictError) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(InvalidError)
async def invalid_error(request: Request, exc: InvalidError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(Exception)
async def unhandled_error(request: Request, exc: Exception) -> JSONResponse:
    """An exception no route handled used to reach the browser as a bare 500
    with no CORS headers (Starlette's error middleware sits outside the CORS
    middleware), which the browser reports as a network failure, and the screen
    said "Could not reach the backend" for what was a server bug. This answers
    with a JSON message the screen can show, and the CORS header the browser
    needs to let the page read it. The traceback is still logged by Starlette,
    which re-raises after this handler."""
    request_id = request.scope.get("request_id", "-")
    logger.error("Unhandled error on %s %s (request %s)", request.method, request.url.path, request_id)
    origin = request.headers.get("origin")
    headers = {"X-Request-ID": request_id}
    if "*" in CORS_ORIGINS:
        headers["Access-Control-Allow-Origin"] = "*"
    elif origin in CORS_ORIGINS:
        headers["Access-Control-Allow-Origin"] = origin
        headers["Vary"] = "Origin"
    return JSONResponse(
        status_code=500,
        content={"detail": f"Something went wrong on the server. See the server log for the cause (reference {request_id})."},
        headers=headers,
    )


app.include_router(instrument_types.router)
app.include_router(manufacturers.router)
app.include_router(instrument_models.router)
app.include_router(places.router)
app.include_router(instruments.router)
app.include_router(report_templates.router)
app.include_router(reports.router)
app.include_router(report_photos.router)
app.include_router(saved_filters.router)
app.include_router(field_aliases.router)
app.include_router(attachments.router)
app.include_router(email_intake.router)
app.include_router(email_unsubscribe.router)
app.include_router(translations.router)
app.include_router(translations.settings_router)
app.include_router(model_provider.router)
app.include_router(analytics.router)
app.include_router(home.router)
app.include_router(repeat_repairs.router)
app.include_router(bookit_usage.router)
app.include_router(accuracy.router)
app.include_router(worker_status.router)


@app.get("/health", tags=["meta"])
def health():
    return {"status": "ok"}


@app.get("/health/ready", tags=["meta"])
def health_ready():
    """Ready to serve: the database answers and the attachment folder can be written.
    `/health` only says the process is up; this one is for the platform's readiness probe."""
    problems = []
    try:
        with SessionLocal() as session:
            session.execute(text("SELECT 1"))
    except Exception:  # any failure means not ready; the reason stays out of the response
        problems.append("database")
    try:
        folder = get_settings().attachment_storage_path
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".ready-"):
            pass
    except OSError:
        problems.append("storage")
    if problems:
        return JSONResponse(status_code=503, content={"status": "not ready", "problems": problems})
    return {"status": "ok"}


@app.get("/config", response_model=schemas.AppConfigOut, tags=["meta"])
def get_app_config():
    """§4/§12: the two confidence thresholds, so the frontend can read the
    real backend-configured values instead of hardcoding its own copy (see
    schemas.AppConfigOut) — App.tsx used to duplicate these as its own
    literals, silently drifting from a backend .env change."""
    settings = get_settings()
    return schemas.AppConfigOut(
        field_confidence_threshold=settings.field_confidence_threshold,
        classification_confidence_threshold=settings.classification_confidence_threshold,
        live_claude=settings.model_calls_enabled,
        report_photos_enabled=settings.report_photos_enabled,
    )


# Last, so the API routes above take precedence over files of the same name.
if get_settings().frontend_dist_dir:
    mount_frontend(app, get_settings().frontend_dist_dir)
