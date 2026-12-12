"""Hebrew translation (docs: claude/proposal-hebrew-translation.md).

Covers the translate job, the review states (accept, edit, discard, translate
again), the rule that classification and extraction wait for an accepted
translation, QC printout pages being ignored, the no-key refusal, and the live
path with only the Anthropic client faked.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app import models
from app.services import classification, extraction, translation
from app.services.translation import hebrew_share, identifier_check, identifiers_in

# ---------- helpers ----------


def _upload(client, filename: str, body: bytes = b"%PDF-1.4 fake scan") -> dict:
    report = client.post("/reports", json={"technician_name": "R. Tester"}).json()
    upload = client.post(
        f"/reports/{report['id']}/attachments",
        files={"file": (filename, body, "application/pdf")},
    )
    assert upload.status_code == 201, upload.text
    return {"report": report, "attachment": upload.json()}


def _translate(client, run_worker, attachment_id: str, include_pages: list[int] | None = None) -> dict:
    body = {"include_pages": include_pages} if include_pages else None
    resp = client.post(f"/attachments/{attachment_id}/translate", json=body)
    assert resp.status_code == 202, resp.text
    run_worker()
    return client.get(f"/extraction-jobs/{resp.json()['id']}").json()


def _current(client, attachment_id: str) -> dict:
    resp = client.get(f"/attachments/{attachment_id}/translation")
    assert resp.status_code == 200, resp.text
    return resp.json()


class _FakeMessages:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._responses.pop(0) if len(self._responses) > 1 else self._responses[0]


class _FakeClient:
    def __init__(self, *responses):
        self.messages = _FakeMessages(responses)


def _tool_use(input_dict: dict, stop_reason: str = "tool_use"):
    return SimpleNamespace(content=[SimpleNamespace(type="tool_use", input=input_dict)], stop_reason=stop_reason)


def _translation_input(**overrides) -> dict:
    data = {
        "source_language": "he",
        "hebrew_share": 0.7,
        "translated_text": "Report 2046 | S.N Y9004 | Order 4010348 | 13.08.2026",
        "ignored_pages": [{"page": 2, "reason": "Daily QC report"}, {"page": 3, "reason": "Daily QC report"}],
        "identifiers": ["2046", "Y9004", "4010348", "13.08.2026"],
        "notes": [],
    }
    data.update(overrides)
    return data


@pytest.fixture()
def live(monkeypatch):
    """Switch every service to the live path; the tests install fake clients."""
    monkeypatch.setattr(translation.settings, "use_live_claude", True)  # one shared Settings object
    return monkeypatch


# ---------- pure helpers ----------


def test_hebrew_share_counts_letters_only():
    assert hebrew_share("") == 0.0
    assert hebrew_share("12345 - /") == 0.0
    assert hebrew_share("hello") == 0.0
    assert hebrew_share("שלום") == 1.0
    assert hebrew_share("שלום ab") == pytest.approx(2 / 3)  # "שלום" is 4 letters, "ab" 2 -> 4/6


def test_identifiers_are_tokens_with_digits():
    found = identifiers_in("Report SC99R900001 for BE90006, call 22/09/26 of Cytek Aurora, hello")
    assert "SC99R900001" in found and "BE90006" in found
    assert "hello" not in found and "Cytek" not in found


def test_identifier_check_reports_the_ones_missing_from_the_translation():
    check = identifier_check(["Y9004", "N7-90001"], "S.N Y9004 only", original_text="BE90006")
    assert check["checked"] == 3
    assert check["missing"] == ["N7-90001", "BE90006"]


def test_identifiers_from_a_visual_order_text_layer_are_not_reported_missing():
    # The Omega Distribution text layer (visual order) gives these reordered; the English
    # has them as printed on the form. Found in the live run of 2026-10-15.
    layer = "90006BE 90002B-BC 900001R99SC 900002R99SR 100C"
    english = "Device BE90006, product BC-B90002, call SC99R900001, SR99R900002, Room C100"
    check = identifier_check([], english, original_text=layer)
    assert check == {"checked": 5, "missing": []}


def test_a_different_identifier_is_still_reported_missing_from_a_visual_order_layer():
    # Same letters, different digits: not a reordering, so it is flagged.
    check = identifier_check([], "Device BE90007", original_text="90006BE")
    assert check["missing"] == ["90006BE"]


def test_identifiers_the_model_listed_in_reversed_order_are_not_reported_missing():
    # Live run of 2026-10-16: the model copied these into its own list from the
    # visual-order text layer, while its English has them as printed.
    listed = ["90006BE", "90002B-BC", "900002R99SR"]
    english = "Device BE90006, product BC-B90002, contract SR99R900002"
    check = identifier_check(listed, english)
    assert check == {"checked": 3, "missing": []}


def test_a_listed_identifier_that_differs_is_still_reported_missing():
    # Same letters, different digits: a real difference, not a reordering.
    check = identifier_check(["90006BE", "Y9004"], "Device BE90007, S.N Y9004")
    assert check["missing"] == ["90006BE"]


def test_the_translation_prompt_asks_for_identifiers_as_printed_and_for_signature_state():
    from app.services.translation import _PROMPT

    assert "not 12345AB" in _PROMPT
    assert 'write each one as "signed" or "blank"' in _PROMPT
    assert "does not make it signed" in _PROMPT


# ---------- stub mode: the review flow ----------


def test_a_document_that_is_not_hebrew_needs_no_review(client, run_worker):
    ids = _upload(client, "aria_pm_2026.pdf")
    att = ids["attachment"]["id"]
    job = _translate(client, run_worker, att)
    assert job["status"] == "succeeded" and job["kind"] == "translate"

    current = _current(client, att)
    assert current["status"] == "not_needed"
    assert current["model_text"] is None

    # No gate: classify goes through as it always did.
    assert client.post(f"/attachments/{att}/classify").status_code == 202


def test_a_hebrew_document_waits_for_review_and_blocks_classify_and_extract(client, run_worker):
    ids = _upload(client, "hebrew_cytek_report.pdf")
    att = ids["attachment"]["id"]
    _translate(client, run_worker, att)

    current = _current(client, att)
    assert current["status"] == "pending_review"
    assert current["model_text"] and current["accepted_text"] is None
    assert current["source_language"] == "he"
    # QC printouts are ignored, and the original is untouched and still downloadable.
    assert [p["page"] for p in current["ignored_pages"]] == [2, 3]
    assert client.get(f"/attachments/{att}/file").status_code == 200

    blocked = client.post(f"/attachments/{att}/classify")
    assert blocked.status_code == 409 and "waiting for review" in blocked.json()["detail"]
    assert client.post(f"/attachments/{att}/extract").status_code == 409

    report = client.get(f"/reports/{ids['report']['id']}").json()
    assert report["attachments"][0]["translation_status"] == "pending_review"


def test_admin_can_skip_translation_review_and_restore_it(client, run_worker):
    path = "/admin/translation-review"
    assert client.get(path).json() == {"show_translation_review": True}

    skip = {"show_translation_review": False}
    assert client.put(path, json=skip).json() == skip
    assert client.get(path).json() == skip

    ids = _upload(client, "hebrew_cytek_report.pdf")
    att = ids["attachment"]["id"]
    assert _translate(client, run_worker, att)["status"] == "succeeded"
    current = _current(client, att)
    assert current["status"] == "accepted"
    assert current["model_text"] and current["accepted_text"] == current["model_text"]
    assert current["accepted_at"] is None
    assert client.post(f"/attachments/{att}/classify").status_code == 202
    report = client.get(f"/reports/{ids['report']['id']}").json()
    assert report["status"] == "draft"

    show = {"show_translation_review": True}
    assert client.put(path, json=show).json() == show
    assert client.get(path).json() == show
    next_att = _upload(client, "hebrew_next.pdf", b"%PDF-1.4 another fake scan")["attachment"]["id"]
    assert _translate(client, run_worker, next_att)["status"] == "succeeded"
    assert _current(client, next_att)["status"] == "pending_review"
    assert client.post(f"/attachments/{next_att}/classify").status_code == 409


def test_accepting_unlocks_classification_and_keeps_both_texts(client, run_worker):
    ids = _upload(client, "hebrew_cytek_report.pdf")
    att = ids["attachment"]["id"]
    _translate(client, run_worker, att)
    tid = _current(client, att)["id"]

    accepted = client.post(f"/translations/{tid}/accept", json={"accepted_text": "Edited English text, S.N Y9004"})
    assert accepted.status_code == 200
    body = accepted.json()
    assert body["status"] == "accepted"
    assert body["accepted_text"] == "Edited English text, S.N Y9004"
    assert body["model_text"] != body["accepted_text"]  # the model's text is kept as it was
    assert body["accepted_at"] is not None

    assert client.post(f"/attachments/{att}/classify").status_code == 202


def test_accept_without_text_accepts_the_models_text(client, run_worker):
    att = _upload(client, "hebrew_a.pdf")["attachment"]["id"]
    _translate(client, run_worker, att)
    current = _current(client, att)
    body = client.post(f"/translations/{current['id']}/accept").json()
    assert body["accepted_text"] == current["model_text"]


def test_a_translation_can_only_be_accepted_once_and_not_blank(client, run_worker):
    att = _upload(client, "hebrew_a.pdf")["attachment"]["id"]
    _translate(client, run_worker, att)
    tid = _current(client, att)["id"]
    assert client.post(f"/translations/{tid}/accept", json={"accepted_text": "   "}).status_code == 422
    assert client.post(f"/translations/{tid}/accept").status_code == 200
    again = client.post(f"/translations/{tid}/accept")
    assert again.status_code == 409


def test_discard_goes_back_to_the_original_flow(client, run_worker):
    att = _upload(client, "hebrew_a.pdf")["attachment"]["id"]
    _translate(client, run_worker, att)
    tid = _current(client, att)["id"]
    assert client.post(f"/translations/{tid}/discard").json()["status"] == "discarded"
    assert client.post(f"/attachments/{att}/classify").status_code == 202  # as today, on the original
    assert client.post(f"/translations/{tid}/discard").status_code == 409  # already discarded


def test_translating_again_keeps_the_earlier_one_as_history(client, run_worker):
    att = _upload(client, "hebrew_a.pdf")["attachment"]["id"]
    _translate(client, run_worker, att)
    first = _current(client, att)
    client.post(f"/translations/{first['id']}/accept")

    _translate(client, run_worker, att)
    second = _current(client, att)
    assert second["id"] != first["id"] and second["status"] == "pending_review"

    history = client.get(f"/attachments/{att}/translations").json()
    assert [t["id"] for t in history] == [second["id"], first["id"]]
    assert history[1]["status"] == "superseded"
    # The superseded translation can no longer be accepted or discarded.
    assert client.post(f"/translations/{first['id']}/accept").status_code == 409
    # And the new one blocks classification again until it is reviewed.
    assert client.post(f"/attachments/{att}/classify").status_code == 409


def test_a_qc_page_can_be_included_for_one_report(client, run_worker):
    att = _upload(client, "hebrew_a.pdf")["attachment"]["id"]
    _translate(client, run_worker, att)
    assert [p["page"] for p in _current(client, att)["ignored_pages"]] == [2, 3]

    _translate(client, run_worker, att, include_pages=[2])
    current = _current(client, att)
    assert [p["page"] for p in current["ignored_pages"]] == [3]
    assert current["included_pages"] == [2]
    assert "Page 2 included" in current["model_text"]


def test_include_pages_must_start_at_one(client):
    att = _upload(client, "hebrew_a.pdf")["attachment"]["id"]
    assert client.post(f"/attachments/{att}/translate", json={"include_pages": [0]}).status_code == 422


def test_only_one_translation_at_a_time_and_unknown_ids(client):
    att = _upload(client, "hebrew_a.pdf")["attachment"]["id"]
    assert client.post(f"/attachments/{att}/translate").status_code == 202
    assert client.post(f"/attachments/{att}/translate").status_code == 409
    # While it is pending, classify waits too.
    assert client.post(f"/attachments/{att}/classify").status_code == 409
    missing = "00000000-0000-0000-0000-000000000000"
    assert client.post(f"/attachments/{missing}/translate").status_code == 404
    assert client.get(f"/attachments/{missing}/translation").status_code == 404
    assert client.post(f"/translations/{missing}/accept").status_code == 404
    assert client.get(f"/attachments/{att}/translation").status_code == 404  # none yet


def test_a_finalized_report_cannot_be_translated_or_its_translation_changed(client, run_worker, db_session):
    ids = _upload(client, "hebrew_a.pdf")
    att = ids["attachment"]["id"]
    _translate(client, run_worker, att)
    tid = _current(client, att)["id"]

    report = db_session.get(models.Report, ids["report"]["id"])
    report.status = models.ReportStatus.finalized
    db_session.commit()

    assert client.post(f"/attachments/{att}/translate").status_code == 409
    assert client.post(f"/translations/{tid}/accept").status_code == 409
    assert client.post(f"/translations/{tid}/discard").status_code == 409


def test_there_is_no_route_that_serves_the_translation_as_a_file():
    from app.main import app

    paths = [path for path in app.openapi()["paths"] if "translation" in path]
    assert paths  # the review routes exist
    assert not [p for p in paths if "file" in p or "download" in p or "pdf" in p]


def test_deleting_a_report_removes_its_translations(client, run_worker, db_session):
    ids = _upload(client, "hebrew_a.pdf")
    att = ids["attachment"]["id"]
    _translate(client, run_worker, att)
    assert db_session.query(models.Translation).count() == 1
    assert client.delete(f"/reports/{ids['report']['id']}").status_code == 204
    db_session.expire_all()
    assert db_session.query(models.Translation).count() == 0


def test_a_translate_job_in_flight_blocks_deleting_the_report(client):
    ids = _upload(client, "hebrew_a.pdf")
    assert client.post(f"/attachments/{ids['attachment']['id']}/translate").status_code == 202
    assert client.delete(f"/reports/{ids['report']['id']}").status_code == 409


def test_worker_recovery_fails_a_job_left_translating(db_session, client):
    from app.worker import _recover_orphaned_jobs

    att = _upload(client, "hebrew_a.pdf")["attachment"]["id"]
    job_id = client.post(f"/attachments/{att}/translate").json()["id"]
    job = db_session.get(models.ExtractionJob, job_id)
    job.status = models.ExtractionJobStatus.translating
    db_session.commit()
    assert _recover_orphaned_jobs(db_session) == 1
    db_session.refresh(job)
    assert job.status == models.ExtractionJobStatus.failed


# ---------- no API key ----------


def test_a_hebrew_text_layer_is_refused_without_a_key_and_blocks_classify(client, run_worker, monkeypatch):
    monkeypatch.setattr(translation, "text_layer_hebrew_share", lambda attachment: 0.9)
    att = _upload(client, "scan.pdf")["attachment"]["id"]

    # Never passed on silently: classify and extract wait for a translation.
    blocked = client.post(f"/attachments/{att}/classify")
    assert blocked.status_code == 409 and "Hebrew" in blocked.json()["detail"]

    job = _translate(client, run_worker, att)
    assert job["status"] == "failed"
    assert "Claude API key" in job["error_message"]
    assert client.get(f"/attachments/{att}/translation").status_code == 404


# ---------- live path (client faked) ----------


def test_live_translation_sends_the_page_and_ignores_qc_pages(client, run_worker, live):
    fake = _FakeClient(_tool_use(_translation_input()))
    live.setattr(translation, "_get_client", lambda: fake)
    ids = _upload(client, "cytek_report.pdf")
    att = ids["attachment"]["id"]

    job = _translate(client, run_worker, att)
    assert job["status"] == "succeeded"

    # A scan with no text layer gets the small language check first, then the translation.
    assert len(fake.messages.calls) == 2
    assert fake.messages.calls[0]["tool_choice"] == {"type": "tool", "name": "record_language"}
    call = fake.messages.calls[1]
    content = call["messages"][0]["content"]
    assert content[0]["type"] == "document"  # the page itself, not extracted text
    assert "IGNORE instrument QC printouts" in content[1]["text"]
    assert call["max_tokens"] == 16000
    assert call["tool_choice"] == {"type": "tool", "name": "record_translation"}

    current = _current(client, att)
    assert current["status"] == "pending_review" and current["reader"] == "model"
    assert current["hebrew_share"] == pytest.approx(0.7)
    assert [p["page"] for p in current["ignored_pages"]] == [2, 3]
    assert current["identifier_check"] == {"checked": 4, "missing": []}


def test_live_translation_flags_identifiers_that_did_not_survive(client, run_worker, live):
    text = "Report 2046 | S.N Y9004"  # the order number and the date are gone
    fake = _FakeClient(_tool_use(_translation_input(translated_text=text)))
    live.setattr(translation, "_get_client", lambda: fake)
    att = _upload(client, "cytek_report.pdf")["attachment"]["id"]
    _translate(client, run_worker, att)
    assert _current(client, att)["identifier_check"]["missing"] == ["4010348", "13.08.2026"]


def test_live_including_a_page_asks_the_model_and_drops_it_from_the_ignored_list(client, run_worker, live):
    fake = _FakeClient(_tool_use(_translation_input()))  # the model still lists 2 and 3
    live.setattr(translation, "_get_client", lambda: fake)
    att = _upload(client, "cytek_report.pdf")["attachment"]["id"]
    _translate(client, run_worker, att, include_pages=[2])
    prompt = fake.messages.calls[0]["messages"][0]["content"][1]["text"]
    assert "page(s) 2 to be translated" in prompt
    current = _current(client, att)
    assert [p["page"] for p in current["ignored_pages"]] == [3]
    assert current["included_pages"] == [2]


def test_live_english_document_needs_no_review(client, run_worker, live):
    fake = _FakeClient(_tool_use(_translation_input(source_language="en", hebrew_share=0.0, ignored_pages=[])))
    live.setattr(translation, "_get_client", lambda: fake)
    att = _upload(client, "english_scan.pdf")["attachment"]["id"]
    _translate(client, run_worker, att)
    assert _current(client, att)["status"] == "not_needed"
    assert client.post(f"/attachments/{att}/classify").status_code == 202


def test_live_an_english_scan_costs_only_the_small_language_check(client, run_worker, live):
    fake = _FakeClient(_tool_use({"source_language": "en", "hebrew_share": 0.0}))
    live.setattr(translation, "_get_client", lambda: fake)
    att = _upload(client, "english_photo.pdf")["attachment"]["id"]
    job = _translate(client, run_worker, att)
    assert job["status"] == "succeeded"
    assert len(fake.messages.calls) == 1
    call = fake.messages.calls[0]
    assert call["max_tokens"] == 200 and call["tool_choice"] == {"type": "tool", "name": "record_language"}
    assert "Do not translate" in call["messages"][0]["content"][1]["text"]
    assert _current(client, att)["status"] == "not_needed"


def test_live_a_failed_language_check_fails_the_job(client, run_worker, live):
    fake = _FakeClient(_tool_use({"source_language": "he"}))  # no hebrew_share
    live.setattr(translation, "_get_client", lambda: fake)
    att = _upload(client, "scan.pdf")["attachment"]["id"]
    job = _translate(client, run_worker, att)
    assert job["status"] == "failed" and "language check" in job["error_message"]


def test_live_a_text_layer_that_is_not_hebrew_makes_no_model_call(client, run_worker, live):
    fake = _FakeClient(_tool_use(_translation_input()))
    live.setattr(translation, "_get_client", lambda: fake)
    live.setattr(translation, "text_layer_hebrew_share", lambda attachment: 0.0)
    att = _upload(client, "english_text.pdf")["attachment"]["id"]
    _translate(client, run_worker, att)
    assert fake.messages.calls == []
    assert _current(client, att)["status"] == "not_needed"


def test_live_a_cut_off_translation_is_not_saved(client, run_worker, live):
    fake = _FakeClient(_tool_use(_translation_input(), stop_reason="max_tokens"))
    live.setattr(translation, "_get_client", lambda: fake)
    att = _upload(client, "cytek_report.pdf")["attachment"]["id"]
    job = _translate(client, run_worker, att)
    assert job["status"] == "failed" and "cut off" in job["error_message"]
    assert client.get(f"/attachments/{att}/translation").status_code == 404


def test_live_malformed_translation_fails_the_job(client, run_worker, live):
    fake = _FakeClient(_tool_use({"source_language": "he"}))
    live.setattr(translation, "_get_client", lambda: fake)
    att = _upload(client, "cytek_report.pdf")["attachment"]["id"]
    job = _translate(client, run_worker, att)
    assert job["status"] == "failed" and "malformed" in job["error_message"]


def test_classification_and_extraction_read_the_accepted_english(client, run_worker, live):
    translate_client = _FakeClient(_tool_use(_translation_input()))
    live.setattr(translation, "_get_client", lambda: translate_client)
    classify_client = _FakeClient(
        _tool_use(
            {
                "instrument_model": "LSRFortessa",
                "instrument_confidence": 0.95,
                "report_type": "repair",
                "report_type_confidence": 0.92,
            }
        )
    )
    live.setattr(classification, "_get_client", lambda: classify_client)

    ids = _upload(client, "cytek_report.pdf")
    att = ids["attachment"]["id"]
    _translate(client, run_worker, att)
    tid = _current(client, att)["id"]
    client.post(f"/translations/{tid}/accept", json={"accepted_text": "Accepted English: S.N Y9004"})

    assert client.post(f"/attachments/{att}/classify").status_code == 202
    run_worker()
    sent = classify_client.messages.calls[0]["messages"][0]["content"]
    assert sent[0]["type"] == "text"  # not the original document
    assert "Accepted English: S.N Y9004" in sent[0]["text"]
    assert "<document>" in sent[0]["text"]

    # Extraction too.
    report = client.get(f"/reports/{ids['report']['id']}").json()
    assert report["template_id"]
    extract_client = _FakeClient(_tool_use({}))
    live.setattr(extraction, "_get_client", lambda: extract_client)
    assert client.post(f"/attachments/{att}/extract").status_code == 202
    run_worker()
    sent = extract_client.messages.calls[0]["messages"][0]["content"]
    assert sent[0]["type"] == "text" and "Accepted English" in sent[0]["text"]
    assert "HH:MM" in sent[1]["text"]  # the duration rule is in the extraction prompt


def test_a_discarded_translation_means_the_original_is_sent(client, run_worker, live):
    live.setattr(translation, "_get_client", lambda: _FakeClient(_tool_use(_translation_input())))
    classify_client = _FakeClient(
        _tool_use(
            {
                "instrument_model": "LSRFortessa",
                "instrument_confidence": 0.95,
                "report_type": "repair",
                "report_type_confidence": 0.92,
            }
        )
    )
    live.setattr(classification, "_get_client", lambda: classify_client)
    att = _upload(client, "cytek_report.pdf")["attachment"]["id"]
    _translate(client, run_worker, att)
    client.post(f"/translations/{_current(client, att)['id']}/discard")
    client.post(f"/attachments/{att}/classify")
    run_worker()
    assert classify_client.messages.calls[0]["messages"][0]["content"][0]["type"] == "document"


# ---------- classification of a document from another company ----------


def _classify_live(client, run_worker, live, tool_input: dict, filename="other_company.pdf"):
    fake = _FakeClient(_tool_use(tool_input))
    live.setattr(classification, "_get_client", lambda: fake)
    ids = _upload(client, filename)
    att = ids["attachment"]["id"]
    job_id = client.post(f"/attachments/{att}/classify").json()["id"]
    run_worker()
    return ids, client.get(f"/extraction-jobs/{job_id}").json(), fake


def test_an_instrument_not_in_the_fleet_is_not_forced_into_the_nearest_model(client, run_worker, live):
    ids, job, fake = _classify_live(
        client,
        run_worker,
        live,
        {
            "instrument_model": "(not in the fleet)",
            "instrument_confidence": 0.9,
            "report_type": "installation_upgrade",
            "report_type_confidence": 0.9,
            "instrument_serial": "Y9004",
            "instrument_serial_confidence": 0.95,
            "task_code": "",
            "task_code_confidence": 0,
            "work_order_number": "2046",
            "issuer": "sigma diagnostics",
            "detected_manufacturer": "Cytek Biosciences",
            "detected_model": "Cytek Aurora",
            "report_type_note": "also an annual preventive maintenance visit",
        },
    )
    assert job["status"] == "succeeded"
    result = job["classification"]
    assert result["maker_in_fleet"] is False
    assert result["detected_manufacturer"] == "Cytek Biosciences"
    assert result["detected_model"] == "Cytek Aurora"
    assert result["instrument"]["confidence"] == 0.0  # a placeholder, so the technician picks
    assert result["resolved_template_id"] is None and result["resolved_instrument_id"] is None
    assert result["issuer"] == "sigma diagnostics"
    # The sentinel is offered to the model as a choice.
    tool = fake.messages.calls[0]["tools"][0]
    assert "(not in the fleet)" in tool["input_schema"]["properties"]["instrument_model"]["enum"]
    assert "never pick the nearest model" in fake.messages.calls[0]["messages"][0]["content"][1]["text"]

    report = client.get(f"/reports/{ids['report']['id']}").json()
    assert report["issuer"] == "sigma diagnostics"
    assert report["report_type_note"] == "also an annual preventive maintenance visit"


def test_a_fleet_model_still_resolves_and_leaves_issuer_empty(client, run_worker, live):
    ids, job, _ = _classify_live(
        client,
        run_worker,
        live,
        {
            "instrument_model": "LSRFortessa",
            "instrument_confidence": 0.95,
            "report_type": "repair",
            "report_type_confidence": 0.92,
        },
    )
    result = job["classification"]
    assert result["maker_in_fleet"] is True and result["issuer"] is None
    assert result["resolved_template_id"] is not None
    report = client.get(f"/reports/{ids['report']['id']}").json()
    assert report["issuer"] is None and report["report_type_note"] is None


def test_invisible_characters_in_a_read_are_dropped(client, run_worker, live):
    # A live read returned a lone zero-width space for "no work-order number".
    ids, job, _ = _classify_live(
        client,
        run_worker,
        live,
        {
            "instrument_model": "LSRFortessa",
            "instrument_confidence": 0.95,
            "report_type": "repair",
            "report_type_confidence": 0.92,
            "work_order_number": "​",
            "issuer": "​ ",
        },
    )
    assert job["classification"]["work_order_number"] is None
    assert job["classification"]["issuer"] is None


def test_the_prompt_does_not_call_a_device_number_the_serial(client, run_worker, live):
    # On the Omega Distribution form the "device number" BE90006 is the model code and the
    # "serial number" 900005 is the serial (confirmed by the project owner).
    _, _, fake = _classify_live(
        client,
        run_worker,
        live,
        {
            "instrument_model": "(not in the fleet)",
            "instrument_confidence": 0.9,
            "report_type": "repair",
            "report_type_confidence": 0.9,
            "instrument_serial": "900005",
            "instrument_serial_confidence": 0.9,
        },
    )
    prompt = fake.messages.calls[0]["messages"][0]["content"][1]["text"]
    assert 'labelled "serial number"' in prompt
    assert "can be the model code" in prompt
    assert "serial, which may be labelled" not in prompt


def test_the_prompt_does_not_call_a_customer_order_number_the_work_order(client, run_worker, live):
    # On the Cytek form the service call is 2046 and 4010348 is the customer's
    # order number; the live read once returned the order number as the work
    # order (project owner decided on 2026-10-16 to fix it in this prompt).
    _, _, fake = _classify_live(
        client,
        run_worker,
        live,
        {
            "instrument_model": "(not in the fleet)",
            "instrument_confidence": 0.9,
            "report_type": "installation_upgrade",
            "report_type_confidence": 0.7,
            "instrument_serial": "Y9004",
            "instrument_serial_confidence": 0.9,
            "work_order_number": "2046",
        },
    )
    prompt = fake.messages.calls[0]["messages"][0]["content"][1]["text"]
    assert "service call or service report itself" in prompt
    assert "customer's order number, purchase-order number and customer number are not" in prompt


def test_the_prompt_reads_the_service_call_as_the_work_order_not_the_order_number(client, run_worker, live):
    # On the Cytek form the service call (2046) identifies the visit; the
    # customer order number (4010348) must not be taken for the work order.
    _, _, fake = _classify_live(
        client,
        run_worker,
        live,
        {
            "instrument_model": "(not in the fleet)",
            "instrument_confidence": 0.9,
            "report_type": "installation_upgrade",
            "report_type_confidence": 0.8,
            "instrument_serial": "Y9004",
            "instrument_serial_confidence": 0.9,
            "work_order_number": "2046",
        },
    )
    call = fake.messages.calls[0]
    prompt = call["messages"][0]["content"][1]["text"]
    assert '"service call"' in prompt and "customer order or purchase-order number is not the work order" in prompt
    schema = call["tools"][0]["input_schema"]["properties"]["work_order_number"]["description"]
    assert "never the customer order number" in schema


def test_stub_other_maker_file_is_not_in_the_fleet_until_it_is_added(client, run_worker):
    ids = _upload(client, "othermaker.pdf")
    att = ids["attachment"]["id"]
    job = client.post(f"/attachments/{att}/classify").json()
    run_worker()
    first = client.get(f"/extraction-jobs/{job['id']}").json()["classification"]
    assert first["maker_in_fleet"] is False and first["instrument"]["confidence"] == 0.0
    assert first["detected_model"] == "Cytek Aurora" and first["issuer"] == "sigma diagnostics"
    assert first["resolved_instrument_id"] is None

    added = client.post(
        "/instruments",
        json={
            "name": "Aurora",
            "instrument_type": "flow_cytometer",
            "model": "Cytek Aurora",
            "manufacturer": "Cytek Biosciences",
            "distributor": "sigma diagnostics",
            "serial_number": "ZZ0000",
        },
    )
    assert added.status_code == 201

    job = client.post(f"/attachments/{att}/classify").json()
    run_worker()
    second = client.get(f"/extraction-jobs/{job['id']}").json()["classification"]
    assert second["maker_in_fleet"] is True
    assert second["serial_match"] == "matched"
    assert second["resolved_instrument_id"] == added.json()["id"]
    assert second["report_type_note"] == "preventive_maintenance"


def test_stub_other_maker_serial_can_come_from_the_file_name(client, run_worker):
    att = _upload(client, "hebrew_othermaker-ab12cd-scan.pdf")["attachment"]["id"]
    job = client.post(f"/attachments/{att}/translate").json()
    run_worker()  # the translate job; the file name also says "hebrew"
    assert client.get(f"/extraction-jobs/{job['id']}").json()["status"] == "succeeded"
    client.post(f"/translations/{client.get(f'/attachments/{att}/translation').json()['id']}/accept")
    job = client.post(f"/attachments/{att}/classify").json()
    run_worker()
    result = client.get(f"/extraction-jobs/{job['id']}").json()["classification"]
    assert result["instrument_serial"]["value"] == "AB12CD"
    assert result["maker_in_fleet"] is False


def test_barcode_text_with_an_extra_leading_letter_is_not_reported_missing():
    # Live run of 2026-10-17: the Omega Distribution form prints its report number
    # SC99R900001 under the barcode as *QSC99R900001*, and the model listed
    # the barcode text as an identifier.
    english = "Report number SC99R900001, device BE90006"
    check = identifier_check(["SC99R900001", "QSC99R900001", "BE90006"], english)
    assert check == {"checked": 3, "missing": []}


def test_barcode_echo_also_works_for_a_visual_order_remainder():
    check = identifier_check(["Q900001R99SC"], "Report number SC99R900001")
    assert check["missing"] == []


@pytest.mark.parametrize(
    "listed",
    [
        "QSC99R900002",  # different digits
        "QQSC99R900001",  # two extra letters
        "7SC99R900001",  # a digit, not a letter, in front
        "SC99R900001X",  # trailing, not leading
    ],
)
def test_other_variants_of_a_translated_identifier_are_still_reported_missing(listed):
    check = identifier_check([listed], "Report number SC99R900001")
    assert check["missing"] == [listed]


def test_a_short_remainder_is_never_excused_as_a_barcode_echo():
    check = identifier_check(["XY9004"], "Serial Y9004")
    assert check["missing"] == ["XY9004"]


def test_the_translation_prompt_says_to_list_a_barcode_identifier_once():
    from app.services.translation import _PROMPT

    assert "list the identifier once" in _PROMPT
