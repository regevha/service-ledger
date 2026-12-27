"""Instrument models as records of their own (models plan, step 2).

The model record is the source: renaming it, or changing its manufacturer,
updates the copies on its instruments (and a rename updates the report
templates written for that model name) in the same transaction. Nothing is
merged unless a person asks for it here.
"""
from __future__ import annotations

import csv
import io
import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app import schemas
from app.db import get_db
from app.routers.reports import _csv_cell
from app.services import fault_pattern_summary as summary_svc
from app.services import fault_patterns
from app.services import model_records as svc

router = APIRouter(tags=["instrument-models"])


@router.get("/instrument-models", response_model=list[schemas.InstrumentModelOut])
def list_instrument_models(db: Session = Depends(get_db)):
    return svc.list_models(db)


@router.get("/instrument-models/{model_id}", response_model=schemas.InstrumentModelDetailOut)
def get_instrument_model(model_id: uuid.UUID, db: Session = Depends(get_db)):
    """A model's page: the record, each of its instruments with last service
    date and report counts, and its newest reports."""
    return svc.model_detail(db, model_id)


@router.get("/instrument-models/{model_id}/reliability", response_model=schemas.ModelReliabilityOut)
def get_instrument_model_reliability(model_id: uuid.UUID, db: Session = Depends(get_db)):
    """Days between repairs, common fault categories, parts and labor hours for
    a model's instruments (services/model_reliability.py)."""
    return svc.model_reliability(db, model_id)


@router.get("/instrument-models/{model_id}/fault-patterns", response_model=schemas.ModelFaultPatternsOut)
def get_instrument_model_fault_patterns(model_id: uuid.UUID, db: Session = Depends(get_db)):
    """The model's active fault patterns: the same fault category or part on 2 or more of its units within
    90 days, worked out now from finalized repair reports, with the repairs left out by reason
    (services/fault_patterns.py). Nothing is stored."""
    return fault_patterns.model_fault_patterns(db, model_id, date.today())


_PATTERN_PARAM = Query(..., description="The pattern's `key` from GET /instrument-models/{model_id}/fault-patterns.")
_INSTITUTION_PARAM = Query(
    None,
    description='An institute place id, or "none" for the units with no institute recorded. May be left out when '
    "every affected unit is in one group.",
)


def _summary(db: Session, model_id: uuid.UUID, pattern: str, institution: str | None) -> schemas.FaultPatternSummaryOut:
    return summary_svc.build_summary(db, model_id, pattern, institution, date.today())


def _download(content: bytes, media_type: str, made_on: date, suffix: str) -> Response:
    """A file with only the date in its name (no model or institute), never cached."""
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="fault-pattern-summary-{made_on.isoformat()}.{suffix}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/instrument-models/{model_id}/fault-patterns/summary", response_model=schemas.FaultPatternSummaryOut)
def get_fault_pattern_summary(
    model_id: uuid.UUID,
    pattern: str = _PATTERN_PARAM,
    institution: str | None = _INSTITUTION_PARAM,
    db: Session = Depends(get_db),
):
    """The vendor summary of one active pattern for one institute, exactly what the PDF and CSV hold
    (services/fault_pattern_summary.py). Built now; nothing is stored."""
    return _summary(db, model_id, pattern, institution)


@router.get(
    "/instrument-models/{model_id}/fault-patterns/summary.pdf",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}, "description": "The summary as a PDF."}},
)
def get_fault_pattern_summary_pdf(
    model_id: uuid.UUID,
    pattern: str = _PATTERN_PARAM,
    institution: str | None = _INSTITUTION_PARAM,
    db: Session = Depends(get_db),
):
    """The same summary as a PDF, one pattern per file."""
    summary = _summary(db, model_id, pattern, institution)
    return _download(summary_svc.render_summary_pdf(summary), "application/pdf", summary.made_on, "pdf")


@router.get(
    "/instrument-models/{model_id}/fault-patterns/summary.csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}, "description": "The summary's rows as a CSV."}},
)
def get_fault_pattern_summary_csv(
    model_id: uuid.UUID,
    pattern: str = _PATTERN_PARAM,
    institution: str | None = _INSTITUTION_PARAM,
    db: Session = Depends(get_db),
):
    """The same summary's rows as a CSV; every cell through the reports export's formula guard."""
    summary = _summary(db, model_id, pattern, institution)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    for row in summary_svc.summary_csv_rows(summary):
        writer.writerow(map(_csv_cell, row))
    return _download(buffer.getvalue().encode("utf-8"), "text/csv; charset=utf-8", summary.made_on, "csv")


@router.post("/instrument-models", response_model=schemas.InstrumentModelOut, status_code=201)
def create_instrument_model(payload: schemas.InstrumentModelCreate, db: Session = Depends(get_db)):
    return svc.create_model(db, payload)


@router.patch("/instrument-models/{model_id}", response_model=schemas.InstrumentModelOut)
def update_instrument_model(model_id: uuid.UUID, payload: schemas.InstrumentModelUpdate, db: Session = Depends(get_db)):
    return svc.update_model(db, model_id, payload)


@router.delete("/instrument-models/{model_id}", status_code=204)
def delete_instrument_model(model_id: uuid.UUID, db: Session = Depends(get_db)):
    """Removes a model record that no instrument uses. Report templates written
    for the model's name are left alone."""
    svc.delete_model(db, model_id)


@router.post("/instrument-models/{model_id}/merge", response_model=schemas.InstrumentModelMergeOut)
def merge_instrument_model(model_id: uuid.UUID, payload: schemas.InstrumentModelMerge, db: Session = Depends(get_db)):
    """Moves every instrument of this model (and the templates written for its
    name) to another model of the same instrument type, then removes this one.
    Only a person asks for this; the app never merges by guess."""
    return svc.merge_model(db, model_id, payload)
