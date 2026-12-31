"""BookitLab usage endpoints (docs/features/bookit-usage/API.md): the reservation export upload, the instrument
list suggestions, confirming and clearing matches, the matches and unmatched lists, and the usage figures. Logic
lives in services/bookit_import.py and services/bookit_usage.py (figures); nothing calls BookitLab, an outside
service or Claude.

Behind the same sign-in as the rest of the app. Editors only (R-6): the write endpoints are listed in
EDITOR_ONLY_PATHS so the planned per-user sign-in can guard them; there are no roles today, so nothing is refused
for a role (plan D-9). The figures endpoints only read, so they are not in EDITOR_ONLY_PATHS.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session
from starlette.requests import ClientDisconnect

from app import schemas
from app.config import get_settings
from app.db import get_db
from app.services import bookit_import as svc
from app.services import bookit_usage as usage

router = APIRouter(tags=["bookit-usage"])

# The write endpoints, as (method, path template): editors only once per-user sign-in exists (R-6, plan D-9).
EDITOR_ONLY_PATHS: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/bookit/reservations/upload"),
        ("POST", "/bookit/instrument-list/suggestions"),
        ("PUT", "/bookit/matches/{instrument_id}"),
        ("DELETE", "/bookit/matches/{instrument_id}"),
    }
)

TOO_LARGE = f"The file is too large. The limit is {svc.MAX_UPLOAD_LABEL}."
NO_FILE = "Send the export in the form field `file`."


class BookitCappedBodyRoute(APIRoute):
    """Refuses a body over MAX_UPLOAD_BYTES, whether or not it declares its size (the pattern of
    routers/report_templates.py, with this feature's own limit, plan D-14)."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def capped(request: Request):
            declared = request.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > svc.MAX_UPLOAD_BYTES:
                raise HTTPException(status_code=413, detail=TOO_LARGE)
            # A chunked request declares no size, so count what arrives and stop at the limit.
            chunks: list[bytes] = []
            size = 0
            try:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > svc.MAX_UPLOAD_BYTES:
                        raise HTTPException(status_code=413, detail=TOO_LARGE)
                    chunks.append(chunk)
            except ClientDisconnect as exc:
                raise HTTPException(status_code=400, detail="The upload stopped before it finished.") from exc
            body = b"".join(chunks)
            replayed = False

            async def receive():
                nonlocal replayed
                if replayed:
                    return await request.receive()
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}

            return await handler(Request(request.scope, receive))

        return capped


upload_router = APIRouter(route_class=BookitCappedBodyRoute)

_UPLOAD_ERRORS: dict[int | str, dict] = {
    413: {"description": f"The body is over {svc.MAX_UPLOAD_LABEL}."},
    415: {"description": "Not an .xlsx or .csv file (also old .xls, an unreadable zip, undecodable text)."},
    422: {
        "description": "No `file` field or an empty file; no heading row, a needed heading missing or repeated; "
        f"more than {svc.MAX_ROWS} data rows. Nothing is stored."
    },
}


def _not_counted() -> frozenset[str]:
    return get_settings().bookit_not_counted_status_set


def _body(file: UploadFile | None) -> bytes:
    """The uploaded bytes, read into memory; the framework closes and removes its spooled copy afterwards."""
    if file is None:
        raise HTTPException(status_code=422, detail=NO_FILE)
    return file.file.read()


def _read(call, *args):
    try:
        return call(*args)
    except svc.UnsupportedFileError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from None


@upload_router.post(
    "/bookit/reservations/upload", response_model=schemas.ReservationUploadOut, responses=_UPLOAD_ERRORS
)
def upload_bookit_reservations(
    file: UploadFile | None = File(None, description="The BookitLab reservation export (.xlsx or .csv)."),
    db: Session = Depends(get_db),
) -> schemas.ReservationUploadOut:
    """Reads the reservation export and stores its reservations by BookitLab ID; a reservation already stored is
    updated only when its Last Modified At is newer (AC-02). Only the allowlisted columns are read (AC-09); the
    file is not kept (AC-10)."""
    body = _body(file)
    return _read(svc.upload_reservations, db, body, _not_counted())


@upload_router.post(
    "/bookit/instrument-list/suggestions",
    response_model=schemas.InstrumentListSuggestionsOut,
    responses=_UPLOAD_ERRORS,
)
def suggest_bookit_matches(
    file: UploadFile | None = File(None, description="The BookitLab instrument list export (.xlsx or .csv)."),
    db: Session = Depends(get_db),
) -> schemas.InstrumentListSuggestionsOut:
    """Suggests a Service Ledger instrument for each BookitLab instrument, by serial number first and name second
    (AC-05a). Stores nothing; a person confirms each match with PUT /bookit/matches/{instrument_id}."""
    body = _body(file)
    return _read(svc.instrument_list_suggestions, db, body)


router.include_router(upload_router)


@router.get("/bookit/matches", response_model=list[schemas.BookitMatchOut])
def list_bookit_matches(db: Session = Depends(get_db)) -> list[schemas.BookitMatchOut]:
    """Every instrument with a BookitLab Asset ID, by instrument name, with its reservations and counted hours."""
    return svc.list_matches(db, _not_counted())


@router.put(
    "/bookit/matches/{instrument_id}",
    response_model=schemas.BookitMatchOut,
    responses={
        404: {"description": "Unknown instrument."},
        409: {"model": schemas.BookitMatchConflictOut, "description": "The Asset ID is on another instrument."},
        422: {"description": "The Asset ID is blank or longer than 64 characters."},
    },
)
def set_bookit_match(
    instrument_id: uuid.UUID, payload: schemas.BookitMatchIn, db: Session = Depends(get_db)
) -> schemas.BookitMatchOut | JSONResponse:
    """Confirms a match (AC-04, AC-05a): stores the Asset ID on the instrument and moves that Asset ID's
    reservations to it, in one transaction. Setting the value it already has changes nothing."""
    try:
        return svc.set_match(db, instrument_id, payload.asset_id, _not_counted())
    except svc.AssetIdInUseError as exc:
        return JSONResponse(status_code=409, content={"detail": str(exc), "instrument_id": str(exc.instrument_id)})


@router.delete("/bookit/matches/{instrument_id}", status_code=204, responses={404: {"description": "Unknown instrument."}})
def clear_bookit_match(instrument_id: uuid.UUID, db: Session = Depends(get_db)) -> Response:
    """Clears the instrument's Asset ID; its reservations become unmatched and are kept (AC-05)."""
    svc.clear_match(db, instrument_id)
    return Response(status_code=204)


@router.get("/bookit/unmatched", response_model=list[schemas.UnmatchedAssetOut])
def list_bookit_unmatched(db: Session = Depends(get_db)) -> list[schemas.UnmatchedAssetOut]:
    """Reservations whose Asset ID matches no instrument, one row per Asset ID, most counted hours first."""
    return svc.list_unmatched(db, _not_counted())


# --- Usage figures (AC-06 to AC-08): read only -----------------------------------------------------------------


@router.get(
    "/instruments/{instrument_id}/usage",
    response_model=schemas.InstrumentUsageOut,
    responses={404: {"description": "Unknown instrument."}},
)
def get_instrument_usage(instrument_id: uuid.UUID, db: Session = Depends(get_db)) -> schemas.InstrumentUsageOut:
    """Hours of use per month (AC-06), every month the uploaded reservations cover, next to the instrument's
    repairs and downtime days in each month. A reservation's hours go to the month it starts in."""
    return usage.instrument_usage(db, instrument_id, _not_counted())


@router.get(
    "/instrument-models/{model_id}/usage-reliability",
    response_model=schemas.ModelUsageReliabilityOut,
    responses={404: {"description": "Unknown model."}},
)
def get_model_usage_reliability(model_id: uuid.UUID, db: Session = Depends(get_db)) -> schemas.ModelUsageReliabilityOut:
    """Repairs per 100 hours of use for the model (AC-07), over each instrument's covered period; withheld below
    the minimum number of repairs or with no hours, and the instruments without usage data listed."""
    return usage.model_usage_reliability(db, model_id, _not_counted())


@router.get(
    "/reports/{report_id}/booked-hours",
    response_model=schemas.ReportBookedHoursOut,
    responses={404: {"description": "Unknown report."}},
)
def get_report_booked_hours(report_id: uuid.UUID, db: Session = Depends(get_db)) -> schemas.ReportBookedHoursOut:
    """Booked hours that fell inside the repair's downtime (AC-08), for any report; `known` is false, with a
    reason, when they cannot be worked out."""
    return usage.report_booked_hours(db, report_id, _not_counted())
