# Report intake and review

A lab manager can upload one visit or a set of reports, verify the proposed
values against the original documents and decide when each report is ready
to finalize. A useful review must let the reviewer spot a wrong reading,
even when the system assigns it high confidence.

[Interaction design](DESIGN.md) · [API](API.md) · [Data model](DATA_MODEL.md) · [Walkthrough](../../demo-script.md)

## From upload to review

```mermaid
flowchart TD
    A[Home or New report] --> B[Choose files and group pages]
    B --> C[Upload and check language]
    C -->|Translation needs approval| D[Review translation]
    C -->|Ready| E[Identify instrument and report type]
    D --> E
    E -->|Ambiguous| F[Confirm details]
    E -->|Resolved| G[Read template fields]
    F --> G
    G --> H[Compare with original and correct draft]
    H --> I[Confirm and finish]
    I -->|More work| J[Choose next report or return to queue]
    I -->|Batch complete| K[Return home or upload more]
```

### Choose documents

Start from **Home** or **New report**. Browse, drop files anywhere on the
page or use **Take photo** on a supported phone. Upload HTML individually.
For multiple visits, queue separate reports. For several photos of one
visit, group the pages in reading order before submitting.

If the same bytes were already read under another report, open that report.
A matching work order on a different file warrants comparison. Check whether
the files describe the same visit before counting both.

### Resolve exceptions

When translation review is enabled, compare the English proposal with the
original. Check identifiers and any omitted pages. Accept the translation
with corrections, or discard it to use the original. If review is skipped,
the system can accept the translation automatically.

When the instrument or visit type is uncertain, confirm the relevant unit
and type before extraction. Compare serial numbers when several units share
a model. The selection determines which template provides the fields.

### Check and finish

Compare the date and field values with the original. Correct mistakes and
check any flagged fields. On phones, move through the sections. On desktop,
scroll through the continuous list. [Design](DESIGN.md) describes how to
inspect the full document when an excerpt is insufficient.

Wait for **Saved** before leaving a corrected draft. **Confirm & finish**
finalizes the report. Opening a finalized report starts in read-only mode.
Changing it requires confirmation and an explicit save.

## Acceptance scenarios

| Situation | Expected outcome |
| --- | --- |
| Clean match | The reviewer reaches the fields without having to confirm an unambiguous classification. |
| Refresh during a queue | Uploaded work can resume in the same session. Files still on the device need reselection. |
| A field has no useful excerpt | The reviewer can inspect the original and correct the value. |
| The connection drops during a save | The edit stays visible. After reconnecting, **Retry** can persist it. |
| Another tab saves first | A stale version cannot silently overwrite the newer version in the review flow. |
| Another report is ready | The completion screen shows remaining work. **Review next report** opens it on request. |
| Work remains but no report is ready | **Back to queue** shows pending work and items needing attention. |
| The last report is finalized | **Batch complete** shows the count and offers **Back to home** and **Upload more reports**. |

See [the data model](DATA_MODEL.md) for what survives a browser refresh,
a new extraction or a change of template.
