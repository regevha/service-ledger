"""Defaults in Settings that carry a user decision (docs/PLAN.md)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.config import Settings


def test_job_retention_defaults_to_90_days(monkeypatch: pytest.MonkeyPatch) -> None:
    # D-4 / D-10: finished jobs are kept 90 days unless JOB_RETENTION_DAYS says otherwise.
    monkeypatch.delenv("JOB_RETENTION_DAYS", raising=False)
    assert Settings(_env_file=None).job_retention_days == 90


def test_job_retention_can_be_overridden(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOB_RETENTION_DAYS", "30")
    assert Settings(_env_file=None).job_retention_days == 30


def test_repeat_repair_window_defaults_to_365_days(monkeypatch: pytest.MonkeyPatch) -> None:
    # Repeat repair flag R-2: one year unless REPEAT_REPAIR_WINDOW_DAYS says otherwise.
    monkeypatch.delenv("REPEAT_REPAIR_WINDOW_DAYS", raising=False)
    assert Settings(_env_file=None).repeat_repair_window_days == 365


def test_repeat_repair_window_can_be_overridden(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REPEAT_REPAIR_WINDOW_DAYS", "30")
    assert Settings(_env_file=None).repeat_repair_window_days == 30


@pytest.mark.parametrize("value", ["0", "-1", "abc", "1.5"])
def test_repeat_repair_window_must_be_a_whole_number_of_at_least_1(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("REPEAT_REPAIR_WINDOW_DAYS", value)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_bookit_not_counted_statuses_default(monkeypatch: pytest.MonkeyPatch) -> None:
    # BookitLab usage R-4: cancelled, rejected and no-show spellings are not use, unless the setting says otherwise.
    monkeypatch.delenv("BOOKIT_NOT_COUNTED_STATUSES", raising=False)
    settings = Settings(_env_file=None)
    assert settings.bookit_not_counted_statuses == "Cancelled,Canceled,Rejected,No Show,No-Show,NoShow"
    assert settings.bookit_not_counted_status_set == frozenset(
        {"cancelled", "canceled", "rejected", "no show", "no-show", "noshow"}
    )


def test_bookit_not_counted_statuses_are_trimmed_without_blanks_and_ignore_case(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BOOKIT_NOT_COUNTED_STATUSES", " Cancelled , ,INVENTED HOLD,")
    assert Settings(_env_file=None).bookit_not_counted_status_set == frozenset({"cancelled", "invented hold"})
    monkeypatch.setenv("BOOKIT_NOT_COUNTED_STATUSES", "")
    assert Settings(_env_file=None).bookit_not_counted_status_set == frozenset()
