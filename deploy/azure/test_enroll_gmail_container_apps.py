import argparse
import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import enroll_gmail_container_apps as native
from enroll_gmail_oauth import EnrollmentError

SUBSCRIPTION = "00000000-0000-0000-0000-000000000001"
TARGETS = native.targets(SUBSCRIPTION, "sl-test")
REAL_RESOLVE = native.resolve_subscription


def resource(rid, *, enabled="false", secrets=()):
    return {"id": rid, "properties": {
        "configuration": {"secrets": list(secrets)},
        "template": {"containers": [{
            "command": ["python", "-m", "app.email_poller", "--scheduled"],
            "env": [{"name": "EMAIL_INTAKE_ENABLED", "value": enabled}],
        }]},
    }}


class NativeEnrollmentTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(native, "resolve_subscription", return_value=SUBSCRIPTION))

    def args(self, apply=False):
        return argparse.Namespace(
            subscription=SUBSCRIPTION, environment="sl-test", mailbox="intake@example.invalid",
            client_json=Path("not-read.json") if apply else None, apply=apply,
        )

    def test_dry_run_verifies_only_metadata_no_consent_or_change(self):
        with patch.object(native, "arm_token", return_value="test-arm") as token, \
             patch.object(native, "request_arm", side_effect=[
                 (200, {}, resource(TARGETS[0][1])), (200, {}, resource(TARGETS[1][1])),
             ]) as arm, patch.object(native, "authorize_mailbox") as oauth, \
             patch.object(native, "load_client") as load, patch("sys.stdout", new_callable=io.StringIO) as output:
            native.enroll(self.args())
        token.assert_called_once_with(SUBSCRIPTION)
        self.assertEqual([call.args[1] for call in arm.call_args_list], ["GET", "GET"])
        load.assert_not_called()
        oauth.assert_not_called()
        self.assertIn("Read-only plan", output.getvalue())

    def test_wrong_subscription_resource_stops_before_consent(self):
        with patch.object(native, "arm_token", return_value="test-arm"), \
             patch.object(native, "request_arm", return_value=(200, {}, {"id": "/wrong"})), \
             patch.object(native, "authorize_mailbox") as oauth:
            with self.assertRaisesRegex(EnrollmentError, "different poller"):
                native.enroll(self.args(apply=True))
            oauth.assert_not_called()

    def test_enabled_job_stops_before_consent(self):
        with patch.object(native, "arm_token", return_value="test-arm"), \
             patch.object(native, "request_arm", return_value=(200, {}, resource(TARGETS[0][1], enabled="true"))), \
             patch.object(native, "authorize_mailbox") as oauth:
            with self.assertRaisesRegex(EnrollmentError, "Disable email intake on the poller"):
                native.enroll(self.args(apply=True))
            oauth.assert_not_called()

    def test_refuses_wrong_mailbox_without_write(self):
        with patch.object(native, "arm_token", return_value="test-arm"), \
             patch.object(native, "check_target"), patch.object(native, "read_console", return_value="sl-test"), patch.object(native, "load_client", return_value=("id", "secret")), \
             patch.object(native, "authorize_mailbox", side_effect=EnrollmentError("Google authorized a different mailbox.")), \
             patch.object(native, "apply_credential") as apply:
            with self.assertRaisesRegex(EnrollmentError, "different mailbox"):
                native.enroll(self.args(apply=True))
            apply.assert_not_called()

    def test_existing_native_and_key_vault_reference_remain_distinct(self):
        no_vault = {"name": "database-url"}
        ref = {"name": "other", "keyVaultUrl": "https://example.vault.azure.net/secrets/test", "identity": "system"}
        doc = resource(TARGETS[0][1], secrets=[no_vault, ref])
        with patch.object(native, "request_arm", return_value=(200, {}, {"value": [
            {"name": "database-url", "value": "synthetic-db"},
            {"name": "other", "value": "resolved-value-must-not-be-written"},
        ]})):
            rows = native.read_secrets("test-arm", TARGETS[0][1], doc)
        self.assertEqual(rows["other"], ref)
        self.assertEqual(rows["database-url"]["value"], "synthetic-db")

    def test_inventory_mismatch_fails_closed(self):
        doc = resource(TARGETS[0][1], secrets=[{"name": "database-url"}])
        with patch.object(native, "request_arm", return_value=(200, {}, {"value": []})):
            with self.assertRaisesRegex(EnrollmentError, "inventories do not match"):
                native.read_secrets("test-arm", TARGETS[0][1], doc)

    def test_both_targets_receive_same_new_secret_without_other_changes(self):
        old_entry = {"name": "another", "value": "keep"}
        new_entry = {"name": native.SECRET_NAME, "value": "test-new-credential"}
        with patch.object(native, "check_target"), patch.object(native, "read_secrets", side_effect=[
            {}, {}, {"another": old_entry}, {"another": old_entry, native.SECRET_NAME: new_entry},
            {}, {native.SECRET_NAME: new_entry},
        ]), patch.object(native, "patch_secrets") as patch_arm:
            native.apply_credential("test-arm", TARGETS, "test-new-credential")
        self.assertEqual(patch_arm.call_args_list[0].args, ("test-arm", TARGETS[0][1], {
            "another": old_entry, native.SECRET_NAME: new_entry,
        }))
        self.assertEqual(patch_arm.call_args_list[1].args, ("test-arm", TARGETS[1][1], {
            native.SECRET_NAME: new_entry,
        }))

    def test_partial_failure_rolls_back_new_secret_only(self):
        other = {"name": "another", "value": "keep"}
        new = {"name": native.SECRET_NAME, "value": "synthetic-credential"}
        # API PATCH fails without writing; poller's new secret is rolled back.
        with patch.object(native, "check_target"), patch.object(native, "read_secrets", side_effect=[
            {}, {}, {"another": other}, {"another": other, native.SECRET_NAME: new}, {}, {},
            {"another": other, native.SECRET_NAME: new}, {"another": other},
        ]), patch.object(native, "patch_secrets", side_effect=[None, EnrollmentError("Azure returned HTTP 403."), None]) as calls:
            with self.assertRaisesRegex(EnrollmentError, "confirmed or restored"):
                native.apply_credential("test-arm", TARGETS, "synthetic-credential")
        self.assertEqual(calls.call_args_list[-1].args, ("test-arm", TARGETS[0][1], {"another": other}))

    def test_rejects_unsafe_operation_url_before_opening(self):
        with patch.object(native, "build_opener") as opener:
            with self.assertRaisesRegex(EnrollmentError, "outside Azure"):
                native.request_arm("test-arm", "GET", "https://example.invalid/operation")
            opener.assert_not_called()

    def test_patch_polls_trusted_operation_without_forwarding_secret(self):
        location = f"{native.ARM}/operations/test"
        with patch.object(native, "request_arm", side_effect=[
            (202, {"Location": location}, {}), (200, {}, {"status": "Succeeded"}),
        ]) as request:
            native.patch_secrets("test-arm", TARGETS[0][1], {})
        self.assertEqual(request.call_args.args, ("test-arm", "GET", location))


    def test_resolves_the_active_subscription_without_passing_an_override(self):
        data = {"id": SUBSCRIPTION, "tenantId": "00000000-0000-0000-0000-000000000002", "name": "Example test"}
        with patch.object(native, "resolve_subscription", native.resolve_subscription.__wrapped__ if hasattr(native.resolve_subscription, "__wrapped__") else REAL_RESOLVE), patch.object(native, "run_az", return_value=json.dumps(data)) as az:
            self.assertEqual(native.resolve_subscription(None), SUBSCRIPTION)
        self.assertNotIn("--subscription", az.call_args.args[0])

    def test_discovery_ignores_nonstandard_resource_groups(self):
        resources = [{"name": "api-sl-test", "group": "rg-sl-test"}, {"name": "api-another", "group": "wrong"}]
        with patch.object(native, "run_az", return_value=json.dumps(resources)):
            self.assertEqual(native.choose_environment(SUBSCRIPTION), "sl-test")

    def test_multiple_environments_require_selection(self):
        resources = [{"name": "api-sl-test", "group": "rg-sl-test"}, {"name": "api-other", "group": "rg-other"}]
        with patch.object(native, "run_az", return_value=json.dumps(resources)), \
             patch.object(native.sys.stdin, "isatty", return_value=True), \
             patch.object(native, "read_console", return_value="2") as select:
            self.assertEqual(native.choose_environment(SUBSCRIPTION), "sl-test")
            select.assert_called_once()

    def test_wrong_confirmed_target_never_loads_oauth(self):
        with patch.object(native, "arm_token", return_value="test-arm"), patch.object(native, "check_target"), \
             patch.object(native, "read_console", return_value="other"), patch.object(native, "load_client") as load:
            with self.assertRaisesRegex(EnrollmentError, "cancelled"):
                native.enroll(self.args(apply=True))
        load.assert_not_called()

    def test_malformed_second_preflight_has_no_effect(self):
        with patch.object(native, "check_target"), patch.object(native, "read_secrets", side_effect=[
            {}, EnrollmentError("Azure returned malformed secret metadata.")
        ]), patch.object(native, "patch_secrets") as writes:
            with self.assertRaisesRegex(EnrollmentError, "malformed"):
                native.apply_credential("test-arm", TARGETS, "synthetic-credential")
        writes.assert_not_called()

    def test_changed_second_response_after_first_write_rolls_back(self):
        new = {"name": native.SECRET_NAME, "value": "synthetic-credential"}
        with patch.object(native, "check_target"), patch.object(native, "read_secrets", side_effect=[
            {}, {}, {}, {native.SECRET_NAME: new}, EnrollmentError("Azure returned malformed secret metadata."),
            {native.SECRET_NAME: new}, {},
        ]), patch.object(native, "patch_secrets") as writes:
            with self.assertRaisesRegex(EnrollmentError, "confirmed or restored"):
                native.apply_credential("test-arm", TARGETS, "synthetic-credential")
        self.assertEqual(len(writes.call_args_list), 2)
        self.assertEqual(writes.call_args_list[-1].args, ("test-arm", TARGETS[0][1], {}))

    def test_roll_back_read_failure_reports_target(self):
        new = {"name": native.SECRET_NAME, "value": "synthetic-credential"}
        with patch.object(native, "check_target"), patch.object(native, "read_secrets", side_effect=[
            {}, {}, {}, {native.SECRET_NAME: new}, EnrollmentError("malformed metadata"),
            EnrollmentError("could not read"),
        ]), patch.object(native, "patch_secrets"):
            with self.assertRaisesRegex(EnrollmentError, "could not be confirmed for: poller"):
                native.apply_credential("test-arm", TARGETS, "synthetic-credential")


if __name__ == "__main__":
    unittest.main()
