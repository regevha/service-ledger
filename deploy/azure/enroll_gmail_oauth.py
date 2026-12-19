"""Authorize the ServiceLedger Gmail mailbox and write a new Key Vault secret version."""

import argparse
import base64
import hashlib
import json
import re
import secrets
import shutil
import subprocess
import sys
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

REDIRECT_URI = "http://localhost:8765/oauth2/callback"
GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.modify"
SECRET_NAME = "serviceledger-gmail-oauth"


class EnrollmentError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request_json(request, service):
    try:
        with build_opener(NoRedirect()).open(request, timeout=30) as response:
            result = json.load(response)
    except HTTPError as exc:
        exc.close()
        raise EnrollmentError(f"{service} returned HTTP {exc.code}.") from None
    except (OSError, ValueError):
        raise EnrollmentError(f"Could not read a response from {service}.") from None
    if not isinstance(result, dict):
        raise EnrollmentError(f"{service} returned an unexpected response.")
    return result


def load_client(path):
    try:
        client = json.loads(path.read_text(encoding="utf-8-sig"))["web"]
        client_id = client["client_id"]
        client_secret = client["client_secret"]
        redirects = client["redirect_uris"]
        if not client_id or not client_secret or REDIRECT_URI not in redirects:
            raise ValueError
    except (OSError, KeyError, TypeError, ValueError):
        raise EnrollmentError(f"Download the Web application JSON after registering {REDIRECT_URI}.") from None
    return client_id, client_secret


def consent(client_id, mailbox, verifier):
    state = secrets.token_urlsafe(32)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    code = None
    denied = False

    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *args):
            # The callback URL contains a one-time authorization code.
            pass

        def do_GET(self):
            nonlocal code, denied
            target = urlsplit(self.path)
            query = parse_qs(target.query)
            if target.path != "/oauth2/callback" or query.get("state") != [state]:
                self.send_error(404)
                return
            values = query.get("code", [])
            code = values[0] if len(values) == 1 and "error" not in query else None
            denied = code is None
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(b"Return to the terminal to check the enrollment result.")

    params = urlencode({
        "client_id": client_id, "redirect_uri": REDIRECT_URI, "response_type": "code",
        "scope": GMAIL_SCOPE, "access_type": "offline", "prompt": "consent",
        "login_hint": mailbox, "state": state, "code_challenge": challenge,
        "code_challenge_method": "S256",
    })
    try:
        with HTTPServer(("127.0.0.1", 8765), Callback) as server:
            server.timeout = 1
            if not webbrowser.open(f"https://accounts.google.com/o/oauth2/v2/auth?{params}"):
                raise EnrollmentError("Could not open Google consent in the default browser.")
            print("Authorize the dedicated mailbox in the Google window.", flush=True)
            deadline = time.monotonic() + 300
            while not code and not denied and time.monotonic() < deadline:
                server.handle_request()
    except OSError:
        raise EnrollmentError("Could not use the local callback on port 8765.") from None
    if not code:
        raise EnrollmentError("Google consent was denied or no callback arrived within five minutes.")
    return code


def azure_token():
    cli = shutil.which("az")
    if cli is None:
        raise EnrollmentError("Install Azure CLI on this workstation and run az login first.")
    args = [cli, "account", "get-access-token", "--resource", "https://vault.azure.net",
            "--query", "accessToken", "--output", "tsv", "--only-show-errors"]
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=60, check=True)
    except (OSError, subprocess.SubprocessError):
        raise EnrollmentError("Could not authenticate to Key Vault. Check your Azure CLI sign-in.") from None
    token = result.stdout.strip()
    if not token:
        raise EnrollmentError("Azure CLI returned no Key Vault access token.")
    return token


def authorize_mailbox(client_id, client_secret, mailbox):
    verifier = secrets.token_urlsafe(48)
    code = consent(client_id, mailbox, verifier)
    google_token = request_json(Request("https://oauth2.googleapis.com/token", data=urlencode({
        "code": code, "client_id": client_id, "client_secret": client_secret,
        "redirect_uri": REDIRECT_URI, "grant_type": "authorization_code", "code_verifier": verifier,
    }).encode()), "Google OAuth")
    if not google_token.get("refresh_token") or set(google_token.get("scope", "").split()) != {GMAIL_SCOPE}:
        raise EnrollmentError("Google did not return a refresh token with exactly the Gmail modify scope.")
    if "refresh_token_expires_in" in google_token:
        raise EnrollmentError("Google returned time-limited consent. Check the OAuth audience and publishing status.")
    profile = request_json(Request(
        "https://gmail.googleapis.com/gmail/v1/users/me/profile",
        headers={"Authorization": f"Bearer {google_token['access_token']}"},
    ), "Gmail profile check")
    if profile.get("emailAddress", "").casefold() != mailbox.casefold():
        raise EnrollmentError("Google authorized a different mailbox. No credential was stored.")
    return json.dumps({
        "client_id": client_id, "client_secret": client_secret,
        "refresh_token": google_token["refresh_token"], "mailbox": profile["emailAddress"],
    })


def enroll(args):
    if not re.fullmatch(r"[a-z][a-z0-9-]{1,22}[a-z0-9]", args.vault) or "--" in args.vault:
        raise EnrollmentError("Enter the Azure Key Vault name without a URL.")
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", args.mailbox):
        raise EnrollmentError("Enter the full address of the dedicated mailbox.")
    client_id, client_secret = load_client(args.client_json)
    vault_token = azure_token()
    credential = authorize_mailbox(client_id, client_secret, args.mailbox)
    request_json(Request(
        f"https://{args.vault}.vault.azure.net/secrets/{SECRET_NAME}?api-version=7.4",
        data=json.dumps({"value": credential, "contentType": "application/json"}).encode(),
        headers={"Authorization": f"Bearer {vault_token}", "Content-Type": "application/json"},
        method="PUT",
    ), "Azure Key Vault")
    print(f"Mailbox verified. Saved a version of {SECRET_NAME} in Key Vault.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-json", type=Path, required=True)
    parser.add_argument("--mailbox", required=True)
    parser.add_argument("--vault", required=True)
    try:
        enroll(parser.parse_args())
    except EnrollmentError as exc:
        print(exc, file=sys.stderr)
        return 1
    except (KeyError, TypeError, AttributeError, ValueError):
        print("An OAuth or Key Vault response had an unexpected format.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
