from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import schemas
from app.db import get_db
from app.services.fault_patterns import home_fault_patterns
from app.services.home_summary import home_summary

router = APIRouter(tags=["home"])


@router.get("/home/summary", response_model=schemas.HomeSummaryOut)
def get_home_summary(db: Session = Depends(get_db)) -> schemas.HomeSummaryOut:
    """The figures the Home screen shows: reports waiting (and the oldest), finalized this month against last
    month, and how much of the reading was kept without edits over the last 30 days."""
    return home_summary(db, date.today())


@router.get("/home/fault-patterns", response_model=schemas.HomeFaultPatternsOut)
def get_home_fault_patterns(db: Session = Depends(get_db)) -> schemas.HomeFaultPatternsOut:
    """The Home card: active fault patterns of every model, newest repair first, the first 5 and how many
    more (services/fault_patterns.py)."""
    return home_fault_patterns(db, date.today())
