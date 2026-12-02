# Mixed PDF and photo uploads

**Status:** Deferred design option. Revisit when users regularly need to combine files before uploading a service report.

## Current behavior

ServiceLedger queues several PDFs as separate reports and treats several photos of pages as one report. It asks users to upload PDFs and photos separately when they select both together. An HTML report is uploaded on its own. See the earlier [mixed-upload decision](https://github.com/regevha/service-ledger/issues/326) and the [current upload routing](https://github.com/regevha/service-ledger/blob/e2dbcbf01461baeedb289671a756e6cee8a290f6/frontend/src/uploadFiles.ts).

## Option to revisit

A technician may receive a multipage PDF and take a photo of a missing page or handwritten addendum. A mixed selection could open a **Group pages into reports** screen before anything enters the upload queue.

1. Preview the selected pages and see each page’s source filename and page number.
2. Reorder pages within a report, move a page to another group, or create a new group.
3. Confirm the grouping. Each confirmed group enters the existing queue as one report and proceeds through the usual reading and review flow.

For a first version, keep the current paths for PDFs alone, photos alone, and standalone HTML. Start with deliberate confirmation of mixed selections. Decide whether each PDF should start in its own group and how photos should be presented before the technician assigns them.

## Checks if we pick this up

- Select two PDFs and a photo, append the photo to the first report, and confirm. Exactly two reports enter the queue, with each page in the chosen report and order.
- Cancel or encounter a page preparation error before confirming. The queue stays unchanged and the technician can correct the selection.
- Verify that PDF-only batching, photo-only multipage upload, and standalone HTML still follow their current routes.
- Verify grouping on desktop and phone, including keyboard controls for moving pages and a complete synthetic example through review.

The [published prototype](https://github.com/regevha/service-ledger/tree/4c55ac64824d00cde4c9967d7650ae678c134c17) is a reference for grouping and page assembly. Refresh it against the current intake flow before deciding what to reuse.
