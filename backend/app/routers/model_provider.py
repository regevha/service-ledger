"""Local-only setup endpoints; never return credentials or CLI output."""
import uuid
from datetime import datetime, timezone
from ipaddress import ip_address
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.config import Settings, get_settings
from app.db import get_db
from app.services import job_limits, model_catalog, model_provider

router = APIRouter(prefix="/admin/model-provider", tags=["model provider"])


def _loopback(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        return ip_address(host or "").is_loopback
    except ValueError:
        return False


def _local(request: Request) -> bool:
    if any(name in request.headers for name in ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto")):
        return False
    if not request.client or not _loopback(request.client.host) or not _loopback(request.url.hostname):
        return False
    if request.headers.get("sec-fetch-site") == "cross-site":
        return False
    origin = request.headers.get("origin")
    if origin is None:
        return True
    try:
        url = urlsplit(origin)
        return url.scheme in ("http", "https") and _loopback(url.hostname)
    except ValueError:
        return False


class Choice(BaseModel):
    provider: model_provider.Provider


class ProviderStatus(BaseModel):
    enabled: bool
    dispatch_enabled: bool
    selected: model_provider.Provider | None
    codex: model_provider.CliStatus
    claude_cli: model_provider.CliStatus
    claude: Literal["needs_key", "configured", "verified", "unavailable"]


def _claude_status(settings: Settings) -> Literal["needs_key", "configured", "verified", "unavailable"]:
    if not settings.anthropic_api_key:
        return "needs_key"
    if not settings.local_model_live_calls:
        return "configured"
    return model_provider.claude_status(settings.anthropic_api_key, settings.anthropic_model)


@router.get("")
def status(request: Request) -> ProviderStatus:
    settings = get_settings()
    path = settings.local_model_provider_file
    if path is None or not _local(request):
        return ProviderStatus(enabled=False, dispatch_enabled=False, selected=None, codex="missing",
                              claude="needs_key", claude_cli="missing")
    return ProviderStatus(enabled=True, dispatch_enabled=settings.local_model_live_calls,
                          selected=model_provider.saved_provider(path), codex=model_provider.codex_status(),
                          claude_cli=model_provider.claude_cli_status(), claude=_claude_status(settings))


@router.put("")
def choose(choice: Choice, request: Request) -> ProviderStatus:
    settings = get_settings()
    path = settings.local_model_provider_file
    if path is None or not _local(request):
        raise HTTPException(404)
    if choice.provider == "codex" and model_provider.codex_status() != "ready":
        raise HTTPException(409, "Codex CLI is not signed in or unavailable.")
    if choice.provider == "claude_cli" and model_provider.claude_cli_status() != "ready":
        raise HTTPException(409, "Claude CLI is not signed in with a Claude subscription, or is unavailable.")
    if choice.provider == "claude" and _claude_status(settings) not in ("configured", "verified"):
        raise HTTPException(409, "Claude API connection could not be verified.")
    model_provider.save_provider(path, choice.provider)
    return status(request)


class ModelRule(BaseModel):
    model: str = Field(min_length=1, max_length=128)
    effort: str | None = Field(default=None, max_length=16)


class ModelRules(BaseModel):
    """`document` and `search` are the two simple rows ("Read reports", "AI search");
    the four document tasks may each override `document` (Advanced: per task)."""
    document: ModelRule | None = None
    search: ModelRule | None = None
    classify: ModelRule | None = None
    extract: ModelRule | None = None
    translate: ModelRule | None = None
    language_check: ModelRule | None = None


class Recommendation(BaseModel):
    model: str
    effort: str | None


class Catalog(BaseModel):
    models: list[model_catalog.ModelOption] | None
    rules: ModelRules
    recommended: dict[model_provider.Task, Recommendation]


def _model_catalog(provider: model_provider.Provider, request: Request) -> Catalog:
    settings = get_settings()
    path = settings.local_model_provider_file
    if path is None or not _local(request):
        raise HTTPException(404)
    if provider == "codex":
        models = model_catalog.codex_models() if model_provider.codex_status() == "ready" else None
    elif provider == "claude_cli":
        models = model_catalog.claude_cli_models()
    else:
        models = model_catalog.claude_models(settings.anthropic_api_key) if settings.local_model_live_calls else None
    try:
        saved = model_provider.read_model_rules(path, provider)
        for key, rule in saved.items():
            # Saved before levels were required: show the level its calls send.
            task: model_provider.Task = "extract" if key == "document" else model_provider.as_task(key)
            effort = rule.get("effort") or model_provider.resolve_level(settings, provider, task, rule["model"]).effort
            if effort:
                rule["effort"] = effort
        rules = ModelRules.model_validate(saved)
    except (OSError, ValueError):
        raise HTTPException(409, "Saved model settings could not be read.") from None
    if models is not None:
        models = [model for model in models if model_catalog.eligible_model(model.id)]
    recommended = {}
    for task in model_provider.TASKS:
        choice = model_provider.recommended(settings, provider, task)
        recommended[task] = Recommendation(model=choice.model, effort=choice.effort)
    return Catalog(models=models, rules=rules, recommended=recommended)


class ModelCallOut(BaseModel):
    provider: model_provider.Provider
    task: model_provider.Task
    requested_model: str
    effort: str | None
    source: str
    # None: the response did not name the model that ran (the screen marks the requested one).
    actual_model: str | None
    # From the provider's structured usage for this call; null when it did not report them
    # (and on calls recorded before these were kept). input includes cached input.
    input_tokens: int | None = None
    cached_input_tokens: int | None = None
    output_tokens: int | None = None
    # Measured by the app around the call.
    duration_ms: int | None = None
    # succeeded | failed | fallback (AI search: answered, but the rules were used); calls
    # recorded before outcomes were kept all got a response.
    outcome: str = "succeeded"
    retries: int | None = None
    request_id: str | None = None
    # ISO 8601 UTC; old jobs have no call-level timestamp.
    completed_at: str | None = None
    # The level chosen for the call when the model does not offer it; effort is what was sent.
    wanted_effort: str | None = None


class RecentJob(BaseModel):
    """A report-reading job, or (kind "search") one AI search call kept on this computer."""
    job_id: uuid.UUID
    attachment_id: uuid.UUID | None
    kind: str
    status: str
    completed_at: datetime | None
    calls: list[ModelCallOut]


@router.get("/recent-calls")
def recent_calls(request: Request, db: Session = Depends(get_db)) -> list[RecentJob]:
    """The last report-reading jobs that called a model and the last AI search calls, newest
    first, each call as recorded when it ran (failed ones included)."""
    path = get_settings().local_model_provider_file
    if path is None or not _local(request):
        raise HTTPException(404)
    jobs = db.scalars(
        select(models.ExtractionJob)
        .where(models.ExtractionJob.params["model_calls"].isnot(None))
        .order_by(models.ExtractionJob.completed_at.desc().nulls_last())
        .limit(10)
    )
    entries = [RecentJob(job_id=job.id, attachment_id=job.attachment_id, kind=job.kind.value,
                         status=job.status.value, completed_at=job.completed_at,
                         calls=(job.params or {}).get("model_calls", []))
               for job in jobs]
    valid_searches = 0
    for search in model_provider.recent_search_calls(path):
        try:
            entry = RecentJob(job_id=search["id"], attachment_id=None, kind="search",
                              status=search["call"].get("outcome", "succeeded"),
                              completed_at=search["at"], calls=[search["call"]])
            if entry.completed_at is not None and entry.completed_at.tzinfo is not None:
                entries.append(entry)
                valid_searches += 1
                if valid_searches == 10:
                    break
        except (KeyError, ValueError):  # an entry this version cannot read is left out
            continue
    oldest = datetime.min.replace(tzinfo=timezone.utc)
    return sorted(entries, key=lambda entry: entry.completed_at or oldest, reverse=True)


class JobLimit(BaseModel):
    # Local limit is always positive.
    daily_job_cap: int
    # The server setting (DAILY_JOB_CAP) that applies when nothing is saved here.
    server_default: int
    saved: bool
    used_last_24h: int


class JobLimitChoice(BaseModel):
    # None: go back to the server setting.
    daily_job_cap: int | None = Field(default=None, ge=1, le=model_provider.MAX_DAILY_JOB_CAP)


def _job_limit(db: Session) -> JobLimit:
    settings = get_settings()
    path = settings.local_model_provider_file
    assert path is not None
    return JobLimit(daily_job_cap=model_provider.daily_job_cap(settings), server_default=model_provider.local_cap_ceiling(settings),
                    saved=model_provider.saved_daily_job_cap(path) is not None,
                    used_last_24h=job_limits.jobs_in_window(db))


@router.get("/job-limit")
def job_limit(request: Request, db: Session = Depends(get_db)) -> JobLimit:
    if get_settings().local_model_provider_file is None or not _local(request):
        raise HTTPException(404)
    return _job_limit(db)


@router.put("/job-limit")
def set_job_limit(choice: JobLimitChoice, request: Request, db: Session = Depends(get_db)) -> JobLimit:
    path = get_settings().local_model_provider_file
    if path is None or not _local(request):
        raise HTTPException(404)
    if choice.daily_job_cap is not None and choice.daily_job_cap > model_provider.local_cap_ceiling(get_settings()):
        raise HTTPException(422, 'Local daily limit cannot exceed the server limit.')
    model_provider.save_daily_job_cap(path, choice.daily_job_cap)
    return _job_limit(db)


@router.get("/{provider}/models")
def available_models(provider: model_provider.Provider, request: Request) -> Catalog:
    return _model_catalog(provider, request)


@router.put("/{provider}/models")
def choose_models(provider: model_provider.Provider, choice: ModelRules, request: Request) -> Catalog:
    catalog = _model_catalog(provider, request)
    models = {model.id: model for model in (catalog.models or [])}
    rules: dict[str, dict[str, str]] = {}
    for key in model_provider.RULE_KEYS:
        rule: ModelRule | None = getattr(choice, key)
        if rule is None:
            continue
        if catalog.models is None:
            raise HTTPException(409, "The provider model list could not be checked. Try again.")
        model = models.get(rule.model)
        reads_documents = key != "search"
        if model is None or (reads_documents and not model.image):
            raise HTTPException(409, f"The selected model is not available for {key.replace('_', ' ')}.")
        if rule.effort is None and model.efforts:
            raise HTTPException(409, f"Choose a reasoning level for {key.replace('_', ' ')}.")
        if rule.effort is not None and rule.effort not in model.efforts:
            raise HTTPException(409, "The selected model does not support that reasoning level.")
        rules[key] = {"model": rule.model}
        if rule.effort is not None:
            rules[key]["effort"] = rule.effort
    path = get_settings().local_model_provider_file
    assert path is not None
    model_provider.save_model_rules(path, provider, rules)
    return catalog.model_copy(update={"rules": choice})
