import argparse
import json
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs

import enroll_gmail_oauth as enrollment


class GmailEnrollmentTests(unittest.TestCase):
    def setUp(self):
        self.args = argparse.Namespace(
            vault="test-vault", mailbox="reports@example.org", client_json=Path("client.json")
        )
        self.token = {
            "access_token": "test-access", "refresh_token": "test-refresh", "scope": enrollment.GMAIL_SCOPE
        }
        self.enterContext(patch.object(enrollment, "load_client", return_value=("test-client", "test-secret")))
        self.enterContext(patch.object(enrollment, "azure_token", return_value="test-vault-access"))
        self.consent = self.enterContext(patch.object(enrollment, "consent", return_value="test-code"))
        self.request = self.enterContext(patch.object(enrollment, "request_json"))
        self.output = self.enterContext(patch("builtins.print"))

    def test_writes_the_verified_grant_directly_to_key_vault(self):
        self.request.side_effect = [self.token, {"emailAddress": "Reports@example.org"}, {}]

        enrollment.enroll(self.args)

        exchange, profile, vault = [call.args[0] for call in self.request.call_args_list]
        exchange_form = parse_qs(exchange.data.decode())
        self.assertEqual(exchange_form["grant_type"], ["authorization_code"])
        self.assertEqual(exchange_form["code_verifier"], [self.consent.call_args.args[2]])
        self.assertEqual(profile.get_header("Authorization"), "Bearer test-access")
        self.assertEqual(vault.get_method(), "PUT")
        self.assertEqual(vault.full_url, "https://test-vault.vault.azure.net/secrets/serviceledger-gmail-oauth?api-version=7.4")
        self.assertEqual(vault.get_header("Authorization"), "Bearer test-vault-access")
        payload = json.loads(vault.data)
        self.assertEqual(payload["contentType"], "application/json")
        self.assertEqual(json.loads(payload["value"]), {
            "client_id": "test-client", "client_secret": "test-secret",
            "refresh_token": "test-refresh", "mailbox": "Reports@example.org",
        })
        self.output.assert_called_once_with("Mailbox verified. Saved a version of serviceledger-gmail-oauth in Key Vault.")

    def test_rejects_the_wrong_mailbox_before_writing_to_key_vault(self):
        self.request.side_effect = [self.token, {"emailAddress": "someone-else@example.org"}]

        with self.assertRaisesRegex(enrollment.EnrollmentError, "different mailbox"):
            enrollment.enroll(self.args)

        self.assertEqual(self.request.call_count, 2)
        self.output.assert_not_called()

    def test_rejects_time_limited_consent_before_writing_to_key_vault(self):
        self.request.return_value = {**self.token, "refresh_token_expires_in": 604800}

        with self.assertRaisesRegex(enrollment.EnrollmentError, "time-limited"):
            enrollment.enroll(self.args)

        self.request.assert_called_once()
        self.output.assert_not_called()


if __name__ == "__main__":
    unittest.main()
