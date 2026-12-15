# Lab manager on the instrument: product brief

Status: all six owner questions answered on 2026-12-15 (issue #450); specified by the architect the same day ([API](API.md), [data model](DATA_MODEL.md), [design](DESIGN.md), tasks in `docs/PLAN.md`, section "Lab manager on the instrument"). The owner's guidance for the whole feature: "keep it simple as much as possible". This brief was written by the architect; the lead skipped the separate product step to save cost.

## Problem

Today the lab manager is a value on each report (`Report.technician_name`), typed in the "Your name" box when a report is started (or the "Technician" box of batch upload). The same instrument can show different spellings or a blank, so the Lab manager filter is unreliable. Nobody has ever entered a real value.

## What changes (owner's decisions, 2026-12-15)

1. The lab manager is set and edited **only on the instrument** (the instrument editor). There is no place-level default, and it cannot be edited on a report: the review screen shows it read-only.
2. The old per-report values are **dropped** (`reports.technician_name` is removed, no fallback). This is a destructive migration: it merges only after the owner's explicit yes on its PR.
3. Every report, past ones included, shows the instrument's **current** lab manager. No history.
4. A report whose instrument has no lab manager (or that has no instrument yet) shows none.
5. No automatic name matching: the lab manager is plain text on the instrument (trimmed; blank means none). No lab managers table.
6. The app does not read a lab manager from forms. (Checked 2026-12-15: the extraction and classification prompts already tell the model to leave the engineer's or technician's name out, and the stub reader has no lab manager rule, so nothing there changes; only the typed boxes go.)

Still in force (2026-10-30): the Lab manager field and its filter stay; the filter now matches the instrument's value. Saved filters and the kept search that use the lab manager key keep working. Still in force (2026-10-14): free-text search does not cover the lab manager.

## Non-goals

A lab managers list, name matching, a place-level default, a history of earlier lab managers, a per-report override, and reading the name off documents.

## Acceptance criteria

- AC-01: On the instrument editor (new and edit), a "Lab manager" text box sets the instrument's lab manager; saving it empty, or with spaces only, clears it. Leading and trailing spaces are not stored.
- AC-02: The instrument page shows "Lab manager: <name>" in its header line when one is set, and nothing when none is.
- AC-03: Every report of an instrument (draft, in review, finalized; old and new) shows that instrument's current lab manager in the reports list row, the report page and review screen, the instrument and model pages' report lists, the CSV export (`technician_name` column) and the report PDF ("Lab manager" line).
- AC-04: Changing or clearing an instrument's lab manager changes what all of its reports show, at once, with no other step.
- AC-05: A report whose instrument has no lab manager, or that has no instrument, shows none: "—" in lists and the PDF, an empty CSV cell, and no lab manager line on the review screen.
- AC-06: No screen lets anyone type a lab manager for one report: the intake "Your name" box and batch upload's "Technician" box are gone, and the review screen shows the lab manager as plain text. The API ignores `technician_name` sent to `POST /reports` or `PATCH /reports/{id}/fields` (nothing is stored, the response shows the instrument's value).
- AC-07: The Lab manager filter on the Reports screen and in Analytics keeps its box and finds the reports whose instrument's lab manager contains the typed text, ignoring case; the CSV export with that filter returns the same reports.
- AC-08: A saved filter or kept search that holds the lab manager key (`technician`) opens and runs as before, now matching the instrument's value. No saved filter is changed or lost.
- AC-09: A search question naming a person ("reports by Dana") still becomes the Lab manager condition and is matched against the instrument's value.
- AC-10: Reading a document never sets a lab manager anywhere: a report made from a document shows only its instrument's lab manager.
- AC-11: The lab manager is never sent to the reading or search model, and never written to the debug model log or the app's log lines. Tests and seeds use invented names only ("Dana Example").
- AC-12: Data: `instruments.lab_manager` is added by a reversible migration (upgrade, downgrade, upgrade on a fresh database; `alembic check` clean).
- AC-13: Data: `reports.technician_name` is removed by its own migration, merged only after the owner's yes; downgrade puts back an empty column (the dropped values cannot come back).
- AC-14: Demo: the demo-report seeds set an invented lab manager on the instruments that get demo reports (only where none is set), so the WSL demo shows the feature; the fleet seed used by the tests sets none.
