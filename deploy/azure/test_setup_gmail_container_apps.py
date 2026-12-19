"""Exercise the native Container Apps setup CLI with a synthetic Azure CLI."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SETUP = Path(__file__).with_name("setup-email-intake.sh")
FAKE = r"""
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
def option(flag):
    return args[args.index(flag) + 1] if flag in args else ""
with open(os.environ["AZ_LOG"], "a") as f:
    f.write(json.dumps(args) + "\n")
if "keyvault" in args:
    sys.exit(27)
if args[:2] in (["extension", "add"], ["extension", "show"]):
    sys.exit(0)
if args[:2] == ["account", "show"]:
    print("00000000-0000-0000-0000-000000000001")
elif args[:3] == ["containerapp", "job", "create"]:
    data = Path(option("--yaml")).read_text()
    assert "app.email_poller" in data and "EMAIL_INTAKE_ENABLED, value: \"false\"" in data
    assert "GMAIL_OAUTH" not in data
elif args[:3] == ["containerapp", "job", "show"]:
    if option("-n") == "job-worker-sl-test" or os.environ.get("NO_POLLER"):
        sys.exit(3)
    if "EMAIL_INTAKE_ENABLED" in option("--query"):
        print(os.environ.get("JOB_ENABLED", "false"))
elif "secret" in args and "list" in args:
    if not os.environ.get("MISS_SECRET"):
        print("sl-gmail-oauth")
elif args[:3] == ["containerapp", "secret", "show"]:
    print("synthetic-value")
elif args[:3] == ["acr", "credential", "show"]:
    print("example")
elif args[:2] == ["containerapp", "show"]:
    query = option("--query")
    if "environmentId" in query or "EnvironmentId" in query:
        print("/synthetic/env")
    if "registries" in query:
        print("example.azurecr.io")
    if "image" in query:
        print("example.azurecr.io/test:1")
    if query == "location":
        print("test")
    if "EMAIL_INTAKE_ENABLED" in query:
        print(os.environ.get("API_ENABLED", "true"))
    if "EMAIL_GMAIL_OAUTH" in query:
        print("sl-gmail-oauth")
    if "EMAIL_INTAKE_ADDRESS" in query:
        print("intake-test@example.org")
"""


@unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "Bash test requires POSIX")
class NativeSetupTests(unittest.TestCase):
    def run_setup(self, mode, **options):
        with tempfile.TemporaryDirectory() as d:
            directory = Path(d)
            mock = directory / "az"
            mock.write_text(f"#!{sys.executable}\n" + FAKE, encoding="utf-8")
            mock.chmod(0o700)
            log = directory / "log"
            env = {"PATH": f"{d}:{os.environ['PATH']}", "AZ_LOG": str(log),
                   "EMAIL_INTAKE_ADDRESS": "intake-test@example.org", **options}
            result = subprocess.run(
                ["bash", str(SETUP.resolve()), "sl-test", mode],
                env=env, capture_output=True, text=True, timeout=20,
            )
            calls = [json.loads(line) for line in log.read_text().splitlines()]
        self.assertNotIn("keyvault", [part for call in calls for part in call])
        return result, calls

    def test_prepare_creates_disabled_poller_without_email_credentials(self):
        result, calls = self.run_setup("prepare-native", NO_POLLER="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(any(c[:3] == ["containerapp", "job", "create"] for c in calls))
        self.assertFalse(any("update" in c for c in calls))

    def test_prepare_leaves_existing_poller_unchanged(self):
        result, calls = self.run_setup("prepare-native")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any("update" in c or "create" in c for c in calls))

    def test_manual_step_only_enables_api_and_references_native_secret(self):
        result, calls = self.run_setup("enable-native-api")
        self.assertEqual(result.returncode, 0, result.stderr)
        changes = [c for c in calls if "update" in c]
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0][:2], ["containerapp", "update"])
        self.assertIn("EMAIL_GMAIL_OAUTH=secretref:sl-gmail-oauth", changes[0])

    def test_manual_step_refuses_active_job(self):
        result, calls = self.run_setup("enable-native-api", JOB_ENABLED="true")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(any("update" in c for c in calls))

    def test_rejects_missing_native_secret(self):
        result, calls = self.run_setup("enable-native-api", MISS_SECRET="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(any("update" in c for c in calls))

    def test_scheduled_step_checks_api_and_only_enables_job(self):
        refused, calls = self.run_setup("enable-native-poller", API_ENABLED="false")
        self.assertNotEqual(refused.returncode, 0)
        self.assertFalse(any("update" in c for c in calls))
        result, calls = self.run_setup("enable-native-poller")
        self.assertEqual(result.returncode, 0, result.stderr)
        changes = [c for c in calls if "update" in c]
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0][:3], ["containerapp", "job", "update"])
        self.assertIn("EMAIL_GMAIL_OAUTH=secretref:sl-gmail-oauth", changes[0])


if __name__ == "__main__":
    unittest.main()
