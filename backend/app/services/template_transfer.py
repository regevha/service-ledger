"""Versioned report template bundles. Files contain definitions, not database IDs."""
from __future__ import annotations

import hashlib
import json
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import models, schemas
from app.services import template_transfer_items as items
from app.services.domain_errors import ConflictError, InvalidError, NotFoundError
from app.services.template_records import _field_to_dict
from app.services.template_transfer_items import (
    ImportChoices,
    ImportItems,
    ItemRef,
    MakerDefinition,
    ModelDefinition,
    TypeDefinition,
)

MAX_TEMPLATES = 500
CURRENT_VERSION = 2
MAX_BODY_BYTES = 5 * 1024 * 1024


class ExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[UUID] | None = Field(default=None, min_length=1, max_length=MAX_TEMPLATES)


class TemplateDefinition(schemas.TemplateCreate):
    model_config = ConfigDict(extra="forbid")
    instrument_type: str = Field(min_length=1)


class TemplateBundle(BaseModel):
    """Version 2 adds the instrument types, makers and models the templates reference. Version 1 files
    read as version 2 with empty lists."""

    model_config = ConfigDict(extra="forbid")
    format: Literal["service-ledger-report-templates"]
    version: Literal[1, 2]
    instrument_types: list[TypeDefinition] = Field(default_factory=list, max_length=items.MAX_TYPES)
    manufacturers: list[MakerDefinition] = Field(default_factory=list, max_length=items.MAX_MAKERS)
    models: list[ModelDefinition] = Field(default_factory=list, max_length=items.MAX_MODELS)
    templates: list[TemplateDefinition] = Field(max_length=MAX_TEMPLATES)

    @model_validator(mode="before")
    @classmethod
    def _newer_version(cls, data):
        version = data.get("version") if isinstance(data, dict) else None
        if isinstance(version, int) and not isinstance(version, bool) and version > CURRENT_VERSION:
            raise ValueError("This file was made by a newer ServiceLedger. Update ServiceLedger to import it.")
        return data


class ImportRow(BaseModel):
    index: int
    action: Literal["create", "update", "unchanged"]
    before_fields: list[schemas.TemplateFieldIn] | None = None
    needs: list[ItemRef] = Field(default_factory=list)
    blocked_by: list[ItemRef] = Field(default_factory=list)


class ImportPreview(BaseModel):
    revision: str
    rows: list[ImportRow]
    items: ImportItems


class ImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bundle: TemplateBundle
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    selected: list[int] = Field(min_length=1, max_length=MAX_TEMPLATES)
    choices: ImportChoices = Field(default_factory=ImportChoices)


class ImportResult(BaseModel):
    created: int
    updated: int
    types_created: int = 0
    manufacturers_created: int = 0
    models_created: int = 0
    replaced: int = 0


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
    types, makers, model_records = items.export_items(db, rows)
    return TemplateBundle(
        format="service-ledger-report-templates",
        version=2,
        instrument_types=types,
        manufacturers=makers,
        models=model_records,
        templates=[_definition(row) for row in rows],
    )


def _key(template: TemplateDefinition) -> tuple[str, models.ReportType, str | None]:
    return template.instrument_type, template.report_type, template.model


def _preview(
    db: Session, bundle: TemplateBundle, *, lock: bool = False,
) -> tuple[
    ImportPreview,
    dict[tuple[str, models.ReportType, str | None], models.ReportTemplate],
    items.Plan,
]:
    keys = [_key(t) for t in bundle.templates]
    if len(set(keys)) != len(keys):
        raise InvalidError("The file contains two templates for the same instrument type, report type and model.")
    types = {t.instrument_type for t in bundle.templates}
    plan = items.build_plan(db, bundle.instrument_types, bundle.manufacturers, bundle.models, types, lock=lock)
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
    per_template: list[list[ItemRef]] = []
    for index, template in enumerate(bundle.templates):
        needs = items.needs(plan, template.instrument_type, template.model)
        per_template.append(needs)
        blocked = items.blocked_among(plan, needs)
        row = existing.get(keys[index])
        if row is None:
            rows.append(ImportRow(index=index, action="create", needs=needs, blocked_by=blocked))
            snapshot.append(None)
        else:
            stored = _definition(row)
            action: Literal["unchanged", "update"] = "unchanged" if _fields(stored) == _fields(template) else "update"
            rows.append(ImportRow(index=index, action=action, before_fields=stored.fields, needs=needs, blocked_by=blocked))
            snapshot.append([str(row.id), stored.model_dump(mode="json")])
    items.attach_used_by(plan, per_template)
    combined = [bundle.model_dump(mode="json"), snapshot, items.snapshot(plan, types)]
    revision = hashlib.sha256(json.dumps(combined, sort_keys=True).encode()).hexdigest()
    listing = ImportItems(
        types=list(plan.type_items.values()), manufacturers=list(plan.maker_items.values()), models=list(plan.model_items.values())
    )
    return ImportPreview(revision=revision, rows=rows, items=listing), existing, plan


def preview_import(db: Session, bundle: TemplateBundle) -> ImportPreview:
    return _preview(db, bundle)[0]


def apply_import(db: Session, request: ImportRequest) -> ImportResult:
    try:
        return _apply(db, request)
    except Exception:
        db.rollback()  # releases the row locks too; nothing is left half-written
        raise


def _apply(db: Session, request: ImportRequest) -> ImportResult:
    preview, existing, plan = _preview(db, request.bundle, lock=True)
    if preview.revision != request.revision:
        raise ConflictError("The templates changed since preview. Preview the file again before importing.")
    selected = set(request.selected)
    if len(selected) != len(request.selected) or any(i < 0 or i >= len(preview.rows) for i in selected):
        raise InvalidError("Invalid template selection.")
    needed: set[tuple[str, str]] = set()
    for index in selected:
        row = preview.rows[index]
        if row.blocked_by:
            template = request.bundle.templates[index]
            raise InvalidError(
                f"The template '{template.model or '(any model)'}' needs an item that cannot be imported: "
                + ", ".join(f"{ref.kind} '{ref.key}'" for ref in row.blocked_by) + "."
            )
        needed.update((ref.kind, ref.key) for ref in row.needs)
    items.check_choices(plan, request.choices, needed)
    # The flushes inside can hit a creation race too, not only the commit.
    try:
        result = ImportResult(created=0, updated=0)
        counts = items.apply_items(db, plan, request.choices, needed)
        result.types_created = counts["types_created"]
        result.manufacturers_created = counts["manufacturers_created"]
        result.models_created = counts["models_created"]
        result.replaced = counts["replaced"]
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
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("Something changed during import. Nothing was saved; preview again.") from exc
    return result
