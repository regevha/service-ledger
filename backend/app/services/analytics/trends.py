"""Trend helpers (shared by routers/instruments.py and the model comparison)."""
from __future__ import annotations

from collections.abc import Iterator

from app import models, schemas

TREND_MAP_TYPES = {schemas.TemplateFieldType.number_detector, schemas.TemplateFieldType.number_laser}
TRENDABLE_TYPES = {schemas.TemplateFieldType.number, *TREND_MAP_TYPES}


def _numeric_definitions(report: models.Report) -> Iterator[schemas.TrendFieldOut]:
    template = report.applied_template
    if not template:
        return
    for field in template.field_schema.get("fields", []):
        if field["type"] in TRENDABLE_TYPES:
            unit = (field.get("unit") or "").strip() or None
            yield schemas.TrendFieldOut(name=field["name"], type=field["type"], unit=unit)


def trendable_fields(reports: list[models.Report]) -> list[schemas.TrendFieldOut]:
    """Only offer fields whose numeric definitions share one type and unit."""
    fields: dict[str, schemas.TrendFieldOut] = {}
    conflicts: set[str] = set()
    for report in reports:
        for field in _numeric_definitions(report):
            first = fields.setdefault(field.name, field)
            if (first.type, first.unit) != (field.type, field.unit):
                conflicts.add(field.name)
    return sorted((field for name, field in fields.items() if name not in conflicts), key=lambda f: f.name)


def trend_points(reports: list[models.Report], field: str) -> list[schemas.TrendPointOut]:
    """Skip ambiguous series and only read values from compatible snapshots."""
    definition = next((candidate for candidate in trendable_fields(reports) if candidate.name == field), None)
    if definition is None:
        return []
    points: list[schemas.TrendPointOut] = []
    for report in reports:
        if not any(candidate == definition for candidate in _numeric_definitions(report)):
            continue
        value = report.extracted_fields.get(field) if report.extracted_fields else None
        if definition.type == schemas.TemplateFieldType.number:
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                points.append(schemas.TrendPointOut(report_id=report.id, report_date=report.report_date, value=float(value)))
        elif isinstance(value, dict):
            numeric = {k: float(v) for k, v in value.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
            if numeric:
                points.append(schemas.TrendPointOut(report_id=report.id, report_date=report.report_date, value=numeric))
    return points
