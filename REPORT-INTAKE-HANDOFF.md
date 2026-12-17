# Report intake and review · development snapshot

This branch preserves the unified intake implementation on its original base
`5b6c473`. The first commit after that base contains the implementation and
tests. The next commit contains draft documentation and this handoff.
Use this snapshot for development and comparison. Integrate on a fresh branch
from current main before proposing a merge.

## Start on another machine

1. Fetch and check out `nir/report-intake-snapshot` in a clean checkout.
   Create your own working branch before editing so this checkpoint stays stable.
2. Read [the workflow](docs/features/report-intake/PRODUCT.md) and
   [design notes](docs/features/report-intake/DESIGN.md). Follow the
   [project setup](README.md) using a disposable development database
   dedicated to this revision. Keep databases migrated on newer main separate.
3. Use [the demo](docs/demo-script.md) with synthetic fixtures to explore the
   flow. The stub demonstrates interaction. It cannot measure reading quality.
   Provider configuration, real reports, local adapters and raw run data are
   deliberately absent. Use the repository's supported provider setup for
   authorized live tests.
4. Run the [focused browser checks](frontend/README.md#report-intake-and-review)
   in the dedicated test environment. For a quick frontend unit check run
   `npm test -- isoDay.test.ts uploadFiles.test.ts sharedExcerpt.test.ts` in
   `frontend/`. Backend tests include `test_upload_grouping.py`,
   `test_source_excerpts.py`, `test_date_evidence.py` and
   `test_narrative_evidence.py` under `backend/tests/`.

## Integration work

On 2026-12-17 main was at `f88ab4f`. A three-way comparison against this
implementation found 86 overlapping paths and conflict markers in 63 files.
Recheck against the latest main before porting. Avoid replacing upstream
files wholesale, including the README files.

1. Isolate upload inspection and page composition first. Preserve the
   distinction between pages of an incoming report and supplemental photos.
2. Port the [review state](docs/features/report-intake/DATA_MODEL.md) and
   [API contracts](docs/features/report-intake/API.md). The snapshot's
   migration branches from 0029. Main already reached 0032. Adapt the
   migration to the current chain, check a single head, test upgrades and
   regenerate frontend API types from the integrated backend.
3. Reconcile the queue, interruption recovery, translation undo, photos and
   report completion with upstream. Resolve the day-first service date input
   against SL-205's ISO input convention. Preserve ISO values on the wire.
4. Recheck desktop, phone, keyboard, retry and stale-write flows. Earlier
   focused tests passed on this base. The earlier full browser coverage run
   had a voice-search timeout that passed in isolation. Rerun the complete
   checks on the integrated revision.

## Evidence and performance work still open

- Check complete labels, Cause boundaries, a heading separated from its
  paragraph by a page break, and PARTS rows with wrapped names. Protect
  the working shared date and labor crop. Score wrong sources, incomplete
  crops, missed matches and justified fallbacks separately.
- In a small synthetic pilot, translated scans and images had only a date
  excerpt despite correct core field values. Local OCR missed Hebrew
  letters. Test original positions retained during translation. A zero
  Hebrew count alone is unsafe grounds for skipping translation.
- Compare the same synthetic visit in English and Hebrew as a searchable
  PDF, raster PDF and standalone image. Preserve media types. Include a
  task-code case eligible for local classification. Time upload, queue,
  language detection, translation, classification, extraction, source
  lookup and first usable review separately. Count cached input separately
  within total input and avoid double-counting nested OCR or provider time.
- Keep live provider experiments separate from deterministic crop replay.
  No provider change is selected. Paid Decisions API trials are deferred.
