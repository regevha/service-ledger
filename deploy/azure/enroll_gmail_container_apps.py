"""Enroll Gmail into native Azure Container Apps secrets (plan-only by default)."""

import argparse
import hmac
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener
from uuid import UUID

from enroll_gmail_oauth import EnrollmentError, NoRedirect, authorize_mailbox, load_client

ARM_HOST = "management.azure.com"
ARM = f"https://{ARM_HOST}"
API_VERSION = "2025-07-01"
SECRET_NAME = "sl-gmail-oauth"


class UpdateUncertain(EnrollmentError):
    """Azure may still be applying a mutation."""


def run_az(args):
    cli = shutil.which("az")
    if not cli:
        raise EnrollmentError("Install Azure CLI and sign in to the intended Azure subscription.")
    try:
        return subprocess.run(
            [cli, *args, "--only-show-errors"], check=True,
            capture_output=True, text=True, timeout=60,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        raise EnrollmentError("Azure CLI could not verify access. Check az login and the selected subscription.") from None


def canonical_uuid(value):
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise EnrollmentError("Azure did not report a valid subscription or tenant UUID.") from None


def resolve_subscription(override):
    args = ["account", "show", "--query", "{id:id,name:name,tenantId:tenantId}", "-o", "json"]
    if override:
        args += ["--subscription", canonical_uuid(override)]
    try:
        account = json.loads(run_az(args))
        subscription = canonical_uuid(account["id"])
        tenant = canonical_uuid(account["tenantId"])
        friendly = "".join(c for c in account.get("name", "") if c.isprintable()) or "(unnamed)"
    except (ValueError, KeyError, TypeError):
        raise EnrollmentError("Azure CLI did not return valid account information.") from None
    if override and subscription != canonical_uuid(override):
        raise EnrollmentError("Azure CLI selected a different subscription than the override.")
    print(f"Azure subscription: {friendly} ({subscription}); tenant: {tenant}")
    return subscription


def read_console(prompt):
    try:
        return input(prompt).strip()
    except EOFError:
        raise EnrollmentError("This selection requires an interactive terminal.") from None


def choose_environment(subscription):
    try:
        resources = json.loads(run_az([
            "containerapp", "list", "--subscription", subscription, "--query",
            "[?starts_with(name, 'api-')].{name:name,group:resourceGroup}", "-o", "json",
        ]))
        if not isinstance(resources, list):
            raise ValueError
        names = set()
        for resource in resources:
            name = resource.get("name", "")
            env = name.removeprefix("api-")
            if re.fullmatch(r"api-[a-z][a-z0-9-]{2,13}", name) and resource.get("group") == f"rg-{env}":
                names.add(env)
    except (ValueError, TypeError, AttributeError):
        raise EnrollmentError("Azure CLI did not return a valid Container Apps inventory.") from None
    choices = sorted(names)
    if not choices:
        raise EnrollmentError("No standard ServiceLedger API was found in this subscription; check az account show.")
    if len(choices) == 1:
        print(f"Found one standard ServiceLedger target: {choices[0]}")
        return choices[0]
    print("ServiceLedger deployment candidates:")
    for index, name in enumerate(choices, 1):
        print(f"  {index}. {name} (rg-{name})")
    if not sys.stdin.isatty():
        raise EnrollmentError("More than one deployment matches. Run interactively or pass --environment.")
    choice = read_console("Choose a deployment number (Enter cancels): ")
    if not choice.isascii() or not choice.isdecimal() or not 1 <= int(choice) <= len(choices):
        raise EnrollmentError("No deployment selected.")
    return choices[int(choice) - 1]


def current_mailbox(resource):
    containers = resource.get("properties", {}).get("template", {}).get("containers", [])
    if not containers:
        return None
    matches = [var.get("value") for var in containers[0].get("env", []) if var.get("name") == "EMAIL_INTAKE_ADDRESS"]
    if len(matches) == 1 and matches[0] and matches[0] != "intake@example.invalid":
        return matches[0]
    return None


def arm_token(subscription):
    token = run_az([
        "account", "get-access-token", "--subscription", subscription, "--resource", ARM + "/",
        "--query", "accessToken", "-o", "tsv",
    ]).strip()
    if not token:
        raise EnrollmentError("Azure CLI returned no Azure Resource Manager access token.")
    return token


def request_arm(token, method, url, body=None):
    target = urlsplit(url)
    if target.scheme != "https" or target.netloc != ARM_HOST:
        raise EnrollmentError("Azure returned an operation URL outside Azure Resource Manager.")
    request = Request(
        url, data=json.dumps(body).encode() if body is not None else None, method=method,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with build_opener(NoRedirect()).open(request, timeout=30) as response:
            raw = response.read()
            result = json.loads(raw) if raw else {}
            if not isinstance(result, dict):
                raise ValueError
            return response.status, response.headers, result
    except HTTPError as exc:
        exc.close()
        raise EnrollmentError(f"Azure Resource Manager returned HTTP {exc.code}.") from None
    except (OSError, ValueError):
        error = UpdateUncertain if method == "PATCH" else EnrollmentError
        raise error("Could not read a response from Azure Resource Manager.") from None


def arm_url(resource_id, suffix=""):
    return f"{ARM}{resource_id}{suffix}?api-version={API_VERSION}"


def targets(subscription, environment):
    rg = f"/subscriptions/{subscription}/resourceGroups/rg-{environment}/providers/Microsoft.App"
    # Write poller first: a failure must never leave only the API updated unknowingly.
    return (("poller", f"{rg}/jobs/job-email-{environment}"),
            ("API", f"{rg}/containerApps/api-{environment}"))


def check_target(token, name, resource_id):
    try:
        _, _, resource = request_arm(token, "GET", arm_url(resource_id))
    except EnrollmentError as exc:
        extra = " Use the documented prepare-native step if the poller does not exist." if name == "poller" else ""
        raise EnrollmentError(f"Could not verify the {name} in the specified subscription. {exc}{extra}") from None
    if resource.get("id", "").casefold() != resource_id.casefold():
        raise EnrollmentError(f"Azure returned a different {name} resource; stopped before enrollment.")
    containers = resource.get("properties", {}).get("template", {}).get("containers", [])
    if len(containers) != 1:
        raise EnrollmentError(f"The {name} does not have ServiceLedger's expected single container.")
    flags = [var for var in containers[0].get("env", []) if var.get("name") == "EMAIL_INTAKE_ENABLED"]
    if flags and (len(flags) != 1 or flags[0].get("value", "").strip().lower() != "false"):
        raise EnrollmentError(f"Disable email intake on the {name} before enrollment or rotation.")
    if name == "poller":
        template = containers[0]
        if (((template.get("command") or []) + (template.get("args") or []))
                != ["python", "-m", "app.email_poller", "--scheduled"]):
            raise EnrollmentError("The target job is not the ServiceLedger scheduled email poller.")
    return resource


def secret_index(rows):
    if not isinstance(rows, list):
        raise EnrollmentError("Azure did not return a complete secret list.")
    result = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str) or not row["name"]:
            raise EnrollmentError("Azure returned malformed secret metadata.")
        name = row["name"]
        if name in result:
            raise EnrollmentError("Azure returned duplicate secret metadata.")
        result[name] = row
    return result


def read_secrets(token, resource_id, resource):
    _, _, data = request_arm(token, "POST", arm_url(resource_id, "/listSecrets"))
    try:
        meta = resource.get("properties", {}).get("configuration", {}).get("secrets", [])
        meta_by = secret_index(meta)
        values_by = secret_index(data.get("value"))
    except (AttributeError, TypeError):
        raise EnrollmentError("Azure returned malformed secret metadata.") from None
    if set(values_by) != set(meta_by):
        raise EnrollmentError("Azure secret inventories do not match.")
    result = {}
    for name, row in values_by.items():
        info = meta_by[name]
        # Azure can return a resolved Key Vault value. Preserve the reference instead.
        vault = info.get("keyVaultUrl") or row.get("keyVaultUrl")
        identity = info.get("identity") or row.get("identity")
        if isinstance(vault, str) and vault and isinstance(identity, str) and identity:
            result[name] = {"name": name, "keyVaultUrl": vault, "identity": identity}
        elif not vault and not identity and isinstance(row.get("value"), str):
            result[name] = {"name": name, "value": row["value"]}
        else:
            raise EnrollmentError("Azure withheld an existing secret or reference.")
    return result


def same_credential(entry, value):
    candidate = entry.get("value") if entry else None
    return isinstance(candidate, str) and hmac.compare_digest(candidate.encode(), value.encode())


def patch_secrets(token, resource_id, secrets):
    status, headers, result = request_arm(token, "PATCH", arm_url(resource_id), {
        "properties": {"configuration": {"secrets": list(secrets.values())}},
    })
    if status in (201, 202):
        operation = headers.get("Azure-AsyncOperation") or headers.get("Operation-Location") or headers.get("Location")
        if not operation:
            raise UpdateUncertain("Azure accepted the secret update without a status URL.")
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            try:
                status, _, result = request_arm(token, "GET", operation)
            except EnrollmentError as exc:
                raise UpdateUncertain(str(exc)) from None
            state = str(result.get("status") or result.get("properties", {}).get("provisioningState") or "").lower()
            if state in {"failed", "canceled", "cancelled"}:
                raise EnrollmentError("Azure did not complete the secret update.")
            if state == "succeeded" or (status in (200, 204) and not state):
                return
            time.sleep(2)
        raise UpdateUncertain("Azure secret update is still pending or its outcome is unknown.")
    if status not in (200, 204) or str(result.get("properties", {}).get("provisioningState", "")).lower() in {
        "failed", "canceled", "cancelled"
    }:
        raise EnrollmentError("Azure did not confirm the secret update.")


def apply_credential(token, selected, credential):
    # Validate both replacement lists before any PATCH. Re-read immediately before writes
    # so changes unrelated to this credential between preflight and PATCH are preserved.
    for name, resource_id in selected:
        read_secrets(token, resource_id, check_target(token, name, resource_id))
    saved = []
    try:
        for name, resource_id in selected:
            resource = check_target(token, name, resource_id)
            current = read_secrets(token, resource_id, resource)
            saved.append((name, resource_id, current.get(SECRET_NAME)))
            current[SECRET_NAME] = {"name": SECRET_NAME, "value": credential}
            patch_secrets(token, resource_id, current)
            verified = read_secrets(token, resource_id, check_target(token, name, resource_id))
            if not same_credential(verified.get(SECRET_NAME), credential):
                raise EnrollmentError(f"Could not verify the new secret on the {name}.")
    except (EnrollmentError, KeyError, TypeError, AttributeError, ValueError) as exc:
        uncertain = {saved[-1][0]} if saved and isinstance(exc, UpdateUncertain) else set()
        for name, resource_id, old in reversed(saved):
            try:
                current = read_secrets(token, resource_id, check_target(token, name, resource_id))
                if not same_credential(current.get(SECRET_NAME), credential):
                    if current.get(SECRET_NAME) != old:
                        uncertain.add(name)
                    continue
                if old is None:
                    del current[SECRET_NAME]
                else:
                    current[SECRET_NAME] = old
                patch_secrets(token, resource_id, current)
                restored = read_secrets(token, resource_id, check_target(token, name, resource_id))
                if restored.get(SECRET_NAME) != old:
                    uncertain.add(name)
            except (EnrollmentError, KeyError, TypeError, AttributeError, ValueError):
                uncertain.add(name)
        detail = f" Restore could not be confirmed for: {', '.join(sorted(uncertain))}." if uncertain else (
            " The prior target secret was confirmed or restored on attempted resources."
        )
        if uncertain:
            detail += " Wait for Azure operations to settle and recheck both targets before retrying."
        reason = str(exc) if isinstance(exc, EnrollmentError) else "Azure returned malformed metadata."
        raise EnrollmentError(f"{reason}{detail} Keep intake off. No environment variables were changed.") from None


def enroll(args):
    subscription = resolve_subscription(args.subscription)
    environment = args.environment or choose_environment(subscription)
    if not re.fullmatch(r"[a-z][a-z0-9-]{2,13}", environment):
        raise EnrollmentError("Enter the ServiceLedger environment name (3–14 lowercase letters, digits, or hyphens).")
    token = arm_token(subscription)
    selected = targets(subscription, environment)
    found = {name: check_target(token, name, resource_id) for name, resource_id in selected}
    print(f"Target verified: api-{environment} and disabled job-email-{environment} in rg-{environment}.")
    mailbox = args.mailbox or current_mailbox(found["API"])
    if mailbox is not None and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", mailbox):
        raise EnrollmentError("Enter the full address of the dedicated mailbox.")
    if not args.apply:
        print("A configured mailbox is available." if mailbox else "No mailbox chosen; supply the dedicated address when applying.")
        print("Read-only plan. No browser opened, no credential read, and no Azure changes made. Add --apply to enroll.")
        return
    if args.client_json is None:
        raise EnrollmentError("The downloaded Web application --client-json is required with --apply.")
    if not mailbox:
        mailbox = read_console("Dedicated Gmail address: ")
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", mailbox):
            raise EnrollmentError("Enter the full address of the dedicated mailbox.")
    print(f"Confirm the target and dedicated mailbox: {mailbox}")
    if read_console(f"Type {environment} to continue (Enter cancels): ") != environment:
        raise EnrollmentError("Enrollment cancelled before opening the browser or writing any secret.")
    client_id, client_secret = load_client(args.client_json)
    apply_credential(token, selected, authorize_mailbox(client_id, client_secret, mailbox))
    print("Mailbox verified. The native Gmail secret is set on both the API and poller.")
    print("Intake remains off. Follow the documented API-first enablement when ready.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--environment", help="Choose a known environment, skipping discovery")
    parser.add_argument("--subscription", help="Override the Azure CLI active subscription with its exact GUID")
    parser.add_argument("--mailbox", help="Dedicated Gmail address (defaults to existing API setting, if present)")
    parser.add_argument("--client-json", type=Path, help="Downloaded Web application credentials, outside the checkout")
    parser.add_argument("--apply", action="store_true", help="Open consent and write the native secret on both resources")
    try:
        enroll(parser.parse_args(argv))
    except EnrollmentError as exc:
        print(exc, file=sys.stderr)
        return 1
    except (KeyError, TypeError, AttributeError, ValueError):
        print("An OAuth or Azure response had an unexpected format. Keep intake off and check both targets.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Enrollment interrupted. Keep intake off and check both targets before retrying.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
