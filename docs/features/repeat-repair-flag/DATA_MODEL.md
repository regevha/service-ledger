# Repeat repair flag: data model

No schema change: no migration, no new table or column, no new package (R-6, owner decision 2026-12-16, plan D-2). Repeat repairs are worked out on each request and never stored. The one new value is a setting, `REPEAT_REPAIR_WINDOW_DAYS` (`Settings.repeat_repair_window_days`, default 365), read from the environment.

Existing columns read (see [API.md](API.md) for how they are used):
- `reports`: `id`, `status` (`finalized` only), `template_snapshot` (`report_type`, `repair` only), `instrument_id`, `report_date` (service date), `fault_noticed_date` (start of a later repair), `finalized_at` (Home period only), `created_at` (tie-break), and in `extracted_fields` the keys `fault_category` and `components_replaced` (`part_name`, `part_number`).
- `instruments`: `id`, `name`, `serial_number`, `model` (text, for Home), `model_id` (model figures).
- `instrument_models`: `id` (404 check).

The demo seed (AC-23, task SL-209) adds rows through the existing tables only: invented `instruments` rows (their `instrument_models` row is made by the existing flush hook in `services/instrument_models.py` from the model text) and finalized `reports` on them, using the generic repair template that `seed_templates` already creates.
