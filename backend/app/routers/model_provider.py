"""Local-only setup endpoints; never return credentials or CLI output."""
from ipaddress import ip_address
from shutil import which
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.config import get_settings
from app.services import model_catalog, model_provider

router = APIRouter(prefix="/admin/model-provider", tags=["model provider"])


def _loopback(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        return ip_address(host or "").is_loopback
    except ValueError:
        return False


def _local(request: Request) -> bool:
    if not request.client or not _loopback(request.client.host) or not _loopback(request.url.hostname):
        return False
    origin = request.headers.get("origin")
    try:
        return origin is None or _loopback(urlsplit(origin).hostname)
    except ValueError:
        return False


class Choice(BaseModel):
    provider: model_provider.Provider


@router.get("")
def status(request: Request):
    settings = get_settings()
    path = settings.local_model_provider_file
    if path is None or not _local(request):
        return {"enabled": False, "selected": None, "codex": "missing", "claude": "needs_key", "claude_cli": False}
    return {
        "enabled": True,
        "selected": model_provider.saved_provider(path),
        "codex": model_provider.codex_status(),
        "claude_cli": which("claude") is not None,
        "claude": model_provider.claude_status(settings.anthropic_api_key, settings.anthropic_model),
    }


@router.put("")
def choose(choice: Choice, request: Request):
    settings = get_settings()
    path = settings.local_model_provider_file
    if path is None or not _local(request):
        raise HTTPException(404)
    if choice.provider == "codex" and model_provider.codex_status() != "ready":
        raise HTTPException(409, "Codex CLI is not signed in or unavailable.")
    if choice.provider == "claude" and model_provider.claude_status(settings.anthropic_api_key, settings.anthropic_model) != "verified":
        raise HTTPException(409, "Claude API connection could not be verified.")
    model_provider.save_provider(path, choice.provider)
    return status(request)



class ModelRule(BaseModel):
    model: str = Field(min_length=1, max_length=128)
    effort: str | None = Field(default=None, max_length=16)


class ModelRules(BaseModel):
    document: ModelRule | None = None
    search: ModelRule | None = None


class Catalog(BaseModel):
    models: list[model_catalog.ModelOption] | None
    rules: ModelRules
    defaults: dict[model_provider.Task, str]


def _model_catalog(provider: model_provider.Provider, request: Request) -> Catalog:
    settings = get_settings()
    path = settings.local_model_provider_file
    if path is None or not _local(request):
        raise HTTPException(404)
    if provider == "codex":
        models = model_catalog.codex_models() if model_provider.codex_status() == "ready" else None
        defaults: dict[model_provider.Task, str] = {
            "document": settings.codex_document_model, "search": settings.codex_search_model,
        }
    else:
        models = model_catalog.claude_models(settings.anthropic_api_key)
        defaults = {"document": settings.anthropic_model, "search": settings.anthropic_search_model}
    try:
        rules = ModelRules.model_validate(model_provider.read_model_rules(path, provider))
    except (OSError, ValueError):
        raise HTTPException(409, "Saved model settings could not be read.") from None
    if models is not None:
        models = [model for model in models if model_catalog.eligible_model(model.id)]
    return Catalog(models=models, rules=rules, defaults=defaults)


@router.get("/{provider}/models")
def available_models(provider: model_provider.Provider, request: Request) -> Catalog:
    return _model_catalog(provider, request)


@router.put("/{provider}/models")
def choose_models(provider: model_provider.Provider, choice: ModelRules, request: Request) -> Catalog:
    catalog = _model_catalog(provider, request)
    models = {model.id: model for model in (catalog.models or [])}
    rules: dict[str, dict[str, str]] = {}
    for task, rule in (("document", choice.document), ("search", choice.search)):
        if rule is None:
            continue
        if catalog.models is None:
            raise HTTPException(409, "The provider model list could not be checked. Try again.")
        model = models.get(rule.model)
        if model is None or (task == "document" and not model.image):
            raise HTTPException(409, f"The selected model is not available for {task}.")
        if rule.effort is not None and rule.effort not in model.efforts:
            raise HTTPException(409, "The selected model does not support that reasoning level.")
        rules[task] = {"model": rule.model}
        if rule.effort is not None:
            rules[task]["effort"] = rule.effort
    path = get_settings().local_model_provider_file
    assert path is not None
    model_provider.save_model_rules(path, provider, rules)
    return catalog.model_copy(update={"rules": choice})
