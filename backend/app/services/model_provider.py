"""Opt-in, machine-local model selection. Only the provider ID is stored."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Literal


def claude_status(api_key: str, model: str) -> Literal["needs_key", "verified", "unavailable"]:
    if not api_key:
        return "needs_key"
    from anthropic import Anthropic, APIError

    try:
        with Anthropic(api_key=api_key, timeout=4, max_retries=0) as client:
            client.models.retrieve(model)
    except APIError:
        return "unavailable"
    return "verified"


Provider = Literal["codex", "claude"]


def saved_provider(path: Path) -> Provider | None:
    try:
        selected = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return None
    if selected == "codex":
        return "codex"
    if selected == "claude":
        return "claude"
    return None


def save_provider(path: Path, provider: Provider) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as pending:
        tmp = Path(pending.name)
        pending.write(provider.encode("ascii"))
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def codex_status() -> Literal["missing", "sign_in_needed", "ready", "unavailable"]:
    executable = shutil.which("codex")
    if not executable:
        return "missing"
    try:
        result = subprocess.run(
            [executable, "login", "status"], stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=4, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unavailable"
    return "ready" if result.returncode == 0 else "sign_in_needed"
