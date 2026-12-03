"""Versioned report template bundles. Files contain definitions, not database IDs."""
from __future__ import annotations

import hashlib
import json
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import models, schemas
from app.services.domain_errors import ConflictError, InvalidError, NotFoundError
from app.services.instrument_types import type_exists
from app.services.template_records import _field_to_dict

MAX_TEMPLATES = 500


class ExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[UUID] | None = Field(default=None, min_length=1, max_length=MAX_TEMPLATES)


class TemplateDefinition(schemas.TemplateCreate):
    model_config = ConfigDict(extra="forbid")
    instrument_type: str = Field(min_length=1)


class TemplateBundle(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal["service-ledger-report-templates"]
    version: Literal[1]
    templates: list[TemplateDefinition] = Field(max_length=MAX_TEMPLATES)


class ImportRow(BaseModel):
    index: int
    action: Literal["create", "update", "unchanged"]
    before_fields: list[schemas.TemplateFieldIn] | None = None


class ImportPreview(BaseModel):
    revision: str
    rows: list[ImportRow]


class ImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bundle: TemplateBundle
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    selected: list[int] = Field(min_length=1, max_length=MAX_TEMPLATES)


class ImportResult(BaseModel):
    created: int
    updated: int


def _definition(row: models.ReportTemplate) -> TemplateDefinition:
    return TemplateDefinition(
        instrument_type=row.instrument_type,
        report_type=row.report_type,
        model=row.model,
        fields=row.field_schema["fields"],
    )


def _fields(definition: TemplateDefinition) -> dict:
    return {"fields": [_field_to_dict(field) for field in definition.fields]}


def export_bundle(db: Session, request: ExportRequest) -> TemplateBundle:
    query = db.query(models.ReportTemplate)
    if request.ids is not None:
        query = query.filter(models.ReportTemplate.id.in_(request.ids))
    rows = query.order_by(
        models.ReportTemplate.instrument_type, models.ReportTemplate.report_type, models.ReportTemplate.model
    ).limit(MAX_TEMPLATES + 1).all()
    if request.ids is not None and len(rows) != len(set(request.ids)):
        raise NotFoundError("One or more selected templates no longer exist. Refresh the list and try again.")
    if len(rows) > MAX_TEMPLATES:
        raise InvalidError(f"Select at most {MAX_TEMPLATES} templates per file.")
    return TemplateBundle(
        format="service-ledger-report-templates", version=1, templates=[_definition(row) for row in rows]
    )


def _key(template: TemplateDefinition) -> tuple[str, models.ReportType, str | None]:
    return template.instrument_type, template.report_type, template.model


def _preview(
    db: Session, bundle: TemplateBundle, *, lock: bool = False,
) -> tuple[ImportPreview, dict[tuple[str, models.ReportType, str | None], models.ReportTemplate]]:
    keys = [_key(t) for t in bundle.templates]
    if len(set(keys)) != len(keys):
        raise InvalidError("The file contains two templates for the same instrument type, report type and model.")
    types = {t.instrument_type for t in bundle.templates}
    for instrument_type in sorted(types):
        if not type_exists(db, instrument_type):
            raise InvalidError(f"Unknown instrument type '{instrument_type}'. Add it before importing.")
    query = db.query(models.ReportTemplate).filter(models.ReportTemplate.instrument_type.in_(types))
    if lock:
        query = query.order_by(models.ReportTemplate.id).with_for_update()
    wanted = set(keys)
    existing = {
        key: row for row in query.all()
        if (key := (row.instrument_type, row.report_type, row.model)) in wanted
    }
    rows = []
    snapshot: list[list[str | dict[str, object]] | None] = []
    for index, template in enumerate(bundle.templates):
        row = existing.get(keys[index])
        if row is None:
            rows.append(ImportRow(index=index, action="create"))
            snapshot.append(None)
        else:
            stored = _definition(row)
            action: Literal["unchanged", "update"] = "unchanged" if _fields(stored) == _fields(template) else "update"
            rows.append(ImportRow(index=index, action=action, before_fields=stored.fields))
            snapshot.append([str(row.id), stored.model_dump(mode="json")])
    combined = [bundle.model_dump(mode="json"), snapshot]
    revision = hashlib.sha256(json.dumps(combined, sort_keys=True).encode()).hexdigest()
    return ImportPreview(revision=revision, rows=rows), existing


def preview_import(db: Session, bundle: TemplateBundle) -> ImportPreview:
    return _preview(db, bundle)[0]


def apply_import(db: Session, request: ImportRequest) -> ImportResult:
    preview, existing = _preview(db, request.bundle, lock=True)
    if preview.revision != request.revision:
        raise ConflictError("The templates changed since preview. Preview the file again before importing.")
    result = ImportResult(created=0, updated=0)
    selected = set(request.selected)
    if len(selected) != len(request.selected) or any(i < 0 or i >= len(preview.rows) for i in selected):
        raise InvalidError("Invalid template selection.")
    for index in sorted(selected):
        info = preview.rows[index]
        template = request.bundle.templates[index]
        if info.action == "unchanged":
            continue
        if info.action == "update":
            existing[_key(template)].field_schema = _fields(template)
            result.updated += 1
        else:
            db.add(models.ReportTemplate(
                instrument_type=template.instrument_type,
                report_type=template.report_type,
                model=template.model,
                field_schema=_fields(template),
            ))
            result.created += 1
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("A template changed during import. Nothing was saved; preview again.") from exc
    return result
