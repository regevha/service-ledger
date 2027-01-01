"""Repeat repair flag endpoints (docs/features/repeat-repair-flag/API.md, plan D-5): the instrument notice,
the report lines, the model figures and the Home card. Worked out on each request from finalized repair
reports (services/repeat_repairs.py); nothing is stored, no job is queued and Claude is never called."""
from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app import schemas
from app.config import get_settings
from app.db import get_db
from app.services import repeat_repairs as svc

router = APIRouter(tags=["repeat-repairs"])


def _window() -> int:
    return get_settings().repeat_repair_window_days


@router.get("/instruments/{instrument_id}/repeat-repairs", response_model=schemas.InstrumentRepeatRepairsOut)
def get_instrument_repeat_repairs(instrument_id: uuid.UUID, db: Session = Depends(get_db)) -> schemas.InstrumentRepeatRepairsOut:
    """The instrument's repeat repairs (later repair newest first), the repairs that could not be compared,
    and how many repairs were not checked."""
    return svc.instrument_repeat_repairs(db, instrument_id, _window(), date.today())


@router.get("/reports/{report_id}/repeat-repair", response_model=schemas.ReportRepeatRepairOut)
def get_report_repeat_repair(report_id: uuid.UUID, db: Session = Depends(get_db)) -> schemas.ReportRepeatRepairOut:
    """For any report: the earlier repair it repeats, and the later repairs that repeated it; `checked` false
    with a reason when the report is not a checked finalized repair."""
    return svc.report_repeat_repair(db, report_id, _window(), date.today())


@router.get("/instrument-models/{model_id}/repeat-repairs", response_model=schemas.ModelRepeatRepairsOut)
def get_model_repeat_repairs(model_id: uuid.UUID, db: Session = Depends(get_db)) -> schemas.ModelRepeatRepairsOut:
    """How many of the model's checked repairs came back within the window (the share is withheld below 3),
    per unit, and how many could not be checked."""
    return svc.model_repeat_repairs(db, model_id, _window(), date.today())


_ALL_PARAM = Query(False, description="true returns every repeat repair of the period (the \"see all\" link).")


@router.get("/home/repeat-repairs", response_model=schemas.HomeRepeatRepairsOut)
def get_home_repeat_repairs(all: bool = _ALL_PARAM, db: Session = Depends(get_db)) -> schemas.HomeRepeatRepairsOut:  # noqa: A002
    """The Home card: repeat repairs whose later repair was finalized in the last 30 days, newest first, the
    first 6 and how many more."""
    return svc.home_repeat_repairs(db, _window(), date.today(), show_all=all)
