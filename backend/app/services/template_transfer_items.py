"""Instrument types, makers and models carried by a template bundle (version 2).

A bundle names them by natural key, never by id: a type by `key`, a maker by name (matched like
`manufacturers.find_maker`, by name or alias), a model by `name`. This module compares them with the
database (new / same / different / blocked), works out which ones a template needs, and writes the
chosen ones. It never commits: `template_transfer.apply_import` owns the single transaction.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app import models
from app.services import manufacturers as makers
from app.services.domain_errors import InvalidError
from app.services.instrument_types import create_type

MAX_TYPES = 200
MAX_MAKERS = 200
MAX_MODELS = 2000
MAX_ALIASES = 50
MAX_NAME = 200

Kind = Literal["type", "manufacturer", "model"]
State = Literal["new", "same", "different", "blocked"]
Choice = Literal["reuse", "replace"]


def _name(value: str) -> str:
    cleaned = makers.clean(value)
    if cleaned is None:
        raise ValueError("A name cannot be blank")
    return cleaned


class TypeDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=MAX_NAME, pattern=r"^[a-z0-9_]+$")
    display_name: str = Field(min_length=1, max_length=MAX_NAME)

    @field_validator("display_name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        return _name(value)


class MakerDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=MAX_NAME)
    aliases: list[Annotated[str, Field(max_length=MAX_NAME)]] = Field(default_factory=list, max_length=MAX_ALIASES)

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        value = _name(value)
        if not makers.normalize(value):
            raise ValueError("The maker needs a name with at least one letter or digit")
        return value

    @field_validator("aliases")
    @classmethod
    def _clean_aliases(cls, value: list[str], info) -> list[str]:
        name = info.data.get("name") or ""
        kept: list[str] = []
        seen = {makers.normalize(name)}
        for raw in value:
            alias = makers.clean(raw)
            if alias and makers.normalize(alias) and makers.normalize(alias) not in seen:
                seen.add(makers.normalize(alias))
                kept.append(alias)
        return kept


class ModelDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=MAX_NAME)
    instrument_type: str = Field(min_length=1, max_length=MAX_NAME)
    manufacturer: str | None = Field(default=None, max_length=MAX_NAME)
    service_interval_months: int | None = Field(default=None, ge=1, le=600)

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        return _name(value)

    @field_validator("manufacturer")
    @classmethod
    def _clean_maker(cls, value: str | None) -> str | None:
        return makers.clean(value)


class ItemRef(BaseModel):
    kind: Kind
    key: str


class ImportItem(BaseModel):
    key: str
    state: State
    before: dict[str, Any] | None = None
    incoming: dict[str, Any]
    used_by: list[int] = Field(default_factory=list)


class ImportItems(BaseModel):
    types: list[ImportItem] = Field(default_factory=list)
    manufacturers: list[ImportItem] = Field(default_factory=list)
    models: list[ImportItem] = Field(default_factory=list)


class ImportChoices(BaseModel):
    """Per item, keyed by natural key. A missing item means reuse."""

    model_config = ConfigDict(extra="forbid")
    types: dict[str, Choice] = Field(default_factory=dict)
    manufacturers: dict[str, Choice] = Field(default_factory=dict)
    models: dict[str, Choice] = Field(default_factory=dict)


# ---------- export ----------


def export_items(
    db: Session, templates: list[models.ReportTemplate]
) -> tuple[list[TypeDefinition], list[MakerDefinition], list[ModelDefinition]]:
    """The types, makers and models the given templates reference. No ids, no notes."""
    names = {t.model for t in templates if t.model}
    records = db.query(models.InstrumentModel).filter(models.InstrumentModel.name.in_(names)).all() if names else []
    type_keys = {t.instrument_type for t in templates} | {r.instrument_type for r in records}
    types = db.query(models.InstrumentType).filter(models.InstrumentType.key.in_(type_keys)).all() if type_keys else []
    maker_ids = {r.manufacturer_id for r in records if r.manufacturer_id}
    found = db.query(models.Manufacturer).filter(models.Manufacturer.id.in_(maker_ids)).all() if maker_ids else []
    by_id = {m.id: m for m in found}
    exported_models = []
    for record in sorted(records, key=lambda r: r.name):
        maker = by_id.get(record.manufacturer_id) if record.manufacturer_id else None
        exported_models.append(ModelDefinition(
            name=record.name,
            instrument_type=record.instrument_type,
            manufacturer=maker.name if maker else record.manufacturer,
            service_interval_months=record.service_interval_months,
        ))
    return (
        [TypeDefinition(key=t.key, display_name=t.display_name) for t in sorted(types, key=lambda t: t.key)],
        [MakerDefinition(name=m.name, aliases=list(m.aliases or [])) for m in sorted(found, key=lambda m: m.name.lower())],
        exported_models,
    )


# ---------- import: file checks ----------


def check_file(
    types: list[TypeDefinition], maker_list: list[MakerDefinition], model_list: list[ModelDefinition]
) -> None:
    """Duplicates inside the file are refused: the same key, the same maker spelling, the same model name."""
    keys = [t.key for t in types]
    if len(set(keys)) != len(keys):
        raise InvalidError("The file lists the same instrument type twice.")
    spelled: dict[str, int] = {}
    for position, maker in enumerate(maker_list):
        for text in (maker.name, *maker.aliases):
            norm = makers.normalize(text)
            if spelled.setdefault(norm, position) != position:
                raise InvalidError(f"The file lists '{text}' for two different makers.")
    names = [m.name for m in model_list]
    if len(set(names)) != len(names):
        raise InvalidError("The file lists the same model twice.")


# ---------- import: plan ----------


@dataclass
class Plan:
    """What the file's types, makers and models are compared with, and how each one came out."""

    file_types: dict[str, TypeDefinition]
    file_makers: list[MakerDefinition]
    file_models: dict[str, ModelDefinition]
    db_types: dict[str, models.InstrumentType]
    db_makers: list[models.Manufacturer]
    db_models: dict[str, models.InstrumentModel]
    type_items: dict[str, ImportItem] = field(default_factory=dict)
    maker_items: dict[str, ImportItem] = field(default_factory=dict)
    model_items: dict[str, ImportItem] = field(default_factory=dict)
    matched: dict[str, "models.Manufacturer | None"] = field(default_factory=dict)  # file maker name -> db maker

    def maker_for(self, text: str | None) -> MakerDefinition | None:
        return makers.find_maker(self.file_makers, text)  # type: ignore[return-value]  # duck-typed: name and aliases

    def canonical(self, text: str | None) -> str | None:
        """The name a maker text ends up with: an existing maker keeps its own name; a new one gets the file's."""
        text = makers.clean(text)
        if text is None:
            return None
        found = self.maker_for(text)
        if found is not None:
            existing = self.matched.get(found.name)
            return existing.name if existing else found.name
        existing_maker = makers.find_maker(self.db_makers, text)
        return existing_maker.name if existing_maker else text


def _maker_state(plan: Plan, maker: MakerDefinition) -> ImportItem:
    existing = makers.find_maker(plan.db_makers, maker.name)
    plan.matched[maker.name] = existing
    incoming: dict[str, Any] = {"name": maker.name, "aliases": list(maker.aliases)}
    clash = any(
        (other := makers.find_maker(plan.db_makers, alias)) is not None and other is not existing
        for alias in maker.aliases
    )
    if clash:
        before = {"name": existing.name, "aliases": list(existing.aliases or [])} if existing else None
        return ImportItem(key=maker.name, state="blocked", before=before, incoming=incoming)
    if existing is None:
        return ImportItem(key=maker.name, state="new", incoming=incoming)
    have = {makers.normalize(existing.name), *(makers.normalize(a) for a in existing.aliases or [])}
    missing = [a for a in maker.aliases if makers.normalize(a) not in have]
    state: State = "same" if makers.normalize(existing.name) == makers.normalize(maker.name) and not missing else "different"
    return ImportItem(
        key=maker.name, state=state, before={"name": existing.name, "aliases": list(existing.aliases or [])}, incoming=incoming
    )


def _model_state(plan: Plan, model: ModelDefinition) -> ImportItem:
    existing = plan.db_models.get(model.name)
    incoming: dict[str, Any] = {
        "instrument_type": model.instrument_type,
        "manufacturer": plan.canonical(model.manufacturer),
        "service_interval_months": model.service_interval_months,
    }
    if existing is None:
        return ImportItem(key=model.name, state="new", incoming=incoming)
    before: dict[str, Any] = {
        "instrument_type": existing.instrument_type,
        "manufacturer": existing.manufacturer,
        "service_interval_months": existing.service_interval_months,
    }
    if existing.instrument_type != model.instrument_type:
        return ImportItem(key=model.name, state="blocked", before=before, incoming=incoming)
    same = (
        makers.normalize(existing.manufacturer or "") == makers.normalize(incoming["manufacturer"] or "")
        and existing.service_interval_months == model.service_interval_months
    )
    return ImportItem(key=model.name, state="same" if same else "different", before=before, incoming=incoming)


def build_plan(
    db: Session,
    types: list[TypeDefinition],
    maker_list: list[MakerDefinition],
    model_list: list[ModelDefinition],
    template_types: set[str],
    *,
    lock: bool = False,
) -> Plan:
    """Compares the file's items with the database. Refuses (422) a model that names a type or maker found
    neither in the file nor in the database, and a template type found in neither. With `lock`, rows are
    locked in the fixed order types, makers, models."""
    check_file(types, maker_list, model_list)
    file_types = {t.key: t for t in types}
    type_query = db.query(models.InstrumentType)
    maker_query = db.query(models.Manufacturer)
    model_query = db.query(models.InstrumentModel)
    if lock:
        type_query = type_query.order_by(models.InstrumentType.id).with_for_update()
        maker_query = maker_query.order_by(models.Manufacturer.id).with_for_update()
        model_query = model_query.order_by(models.InstrumentModel.id).with_for_update()
    plan = Plan(
        file_types=file_types,
        file_makers=list(maker_list),
        file_models={m.name: m for m in model_list},
        db_types={t.key: t for t in type_query.all()},
        db_makers=maker_query.all(),
        db_models={m.name: m for m in model_query.filter(models.InstrumentModel.name.in_([m.name for m in model_list])).all()}
        if model_list else {},
    )
    for key in sorted(template_types - file_types.keys() - plan.db_types.keys()):
        raise InvalidError(f"Unknown instrument type '{key}'. Add it before importing, or use a file that carries it.")
    for model in model_list:
        if model.instrument_type not in file_types and model.instrument_type not in plan.db_types:
            raise InvalidError(f"Model '{model.name}' names the unknown instrument type '{model.instrument_type}'.")
        if model.manufacturer and plan.maker_for(model.manufacturer) is None \
                and makers.find_maker(plan.db_makers, model.manufacturer) is None:
            raise InvalidError(f"Model '{model.name}' names the unknown maker '{model.manufacturer}'.")
    for key, definition in sorted(file_types.items()):
        existing = plan.db_types.get(key)
        incoming = {"display_name": definition.display_name}
        if existing is None:
            plan.type_items[key] = ImportItem(key=key, state="new", incoming=incoming)
        else:
            plan.type_items[key] = ImportItem(
                key=key, state="same" if existing.display_name == definition.display_name else "different",
                before={"display_name": existing.display_name}, incoming=incoming,
            )
    for maker in sorted(maker_list, key=lambda m: m.name.lower()):
        plan.maker_items[maker.name] = _maker_state(plan, maker)
    for model in sorted(model_list, key=lambda m: m.name):
        plan.model_items[model.name] = _model_state(plan, model)
    return plan


def needs(plan: Plan, template_type: str, template_model: str | None) -> list[ItemRef]:
    """The file items one template depends on: its type, its model, and that model's type and maker."""
    refs: list[ItemRef] = []
    if template_type in plan.type_items:
        refs.append(ItemRef(kind="type", key=template_type))
    model = plan.file_models.get(template_model) if template_model else None
    if model is not None:
        refs.append(ItemRef(kind="model", key=model.name))
        if model.instrument_type in plan.type_items and ItemRef(kind="type", key=model.instrument_type) not in refs:
            refs.append(ItemRef(kind="type", key=model.instrument_type))
        maker = plan.maker_for(model.manufacturer)
        if maker is not None:
            refs.append(ItemRef(kind="manufacturer", key=maker.name))
    return refs


def _item(plan: Plan, ref: ItemRef) -> ImportItem:
    return {"type": plan.type_items, "manufacturer": plan.maker_items, "model": plan.model_items}[ref.kind][ref.key]


def blocked_among(plan: Plan, refs: list[ItemRef]) -> list[ItemRef]:
    return [ref for ref in refs if _item(plan, ref).state == "blocked"]


def attach_used_by(plan: Plan, per_template: list[list[ItemRef]]) -> None:
    for index, refs in enumerate(per_template):
        for ref in refs:
            _item(plan, ref).used_by.append(index)


def snapshot(plan: Plan, template_types: set[str]) -> list[Any]:
    """Everything stored that the comparison read, for the revision hash. Makers are all of them: a maker
    created in between can turn a new maker into a clash."""
    type_keys = sorted(set(plan.file_types) | template_types | {m.instrument_type for m in plan.file_models.values()})
    return [
        [[k, [str(plan.db_types[k].id), plan.db_types[k].display_name] if k in plan.db_types else None] for k in type_keys],
        [[str(m.id), m.name, list(m.aliases or [])] for m in sorted(plan.db_makers, key=lambda m: str(m.id))],
        [
            [name, [str(r.id), r.instrument_type, r.manufacturer, r.service_interval_months]]
            for name, r in sorted(plan.db_models.items())
        ],
    ]


# ---------- import: apply ----------


def check_choices(plan: Plan, choices: ImportChoices, needed: set[tuple[str, str]]) -> None:
    """A choice is valid only for a `different` item that a selected template needs."""
    for kind, table, given in (
        ("type", plan.type_items, choices.types),
        ("manufacturer", plan.maker_items, choices.manufacturers),
        ("model", plan.model_items, choices.models),
    ):
        for key, choice in given.items():
            item = table.get(key)
            if item is None:
                raise InvalidError(f"There is no {kind} '{key}' in the file to choose for.")
            if choice == "replace" and item.state != "different":
                raise InvalidError(f"The {kind} '{key}' is {item.state}; only a different one can be replaced.")
            if choice == "replace" and (kind, key) not in needed:
                raise InvalidError(f"No selected template needs the {kind} '{key}'.")


def apply_items(db: Session, plan: Plan, choices: ImportChoices, needed: set[tuple[str, str]]) -> dict[str, int]:
    """Writes the needed items in the order type, maker, model. Flushes, never commits."""
    done = {"types_created": 0, "manufacturers_created": 0, "models_created": 0, "replaced": 0}
    for key, definition in sorted(plan.file_types.items()):
        if ("type", key) not in needed:
            continue
        state = plan.type_items[key].state
        if state == "new":
            create_type(db, definition.display_name, key=key, commit=False)
            done["types_created"] += 1
        elif state == "different" and choices.types.get(key) == "replace":
            plan.db_types[key].display_name = definition.display_name
            done["replaced"] += 1
    db.flush()
    for maker in sorted(plan.file_makers, key=lambda m: m.name.lower()):
        if ("manufacturer", maker.name) not in needed:
            continue
        state = plan.maker_items[maker.name].state
        if state == "new":
            makers.create_maker(db, maker.name, maker.aliases, commit=False)
            done["manufacturers_created"] += 1
        elif state == "different" and choices.manufacturers.get(maker.name) == "replace":
            existing = plan.matched[maker.name]
            if existing is not None and makers.add_aliases(db, existing, [maker.name, *maker.aliases]):
                done["replaced"] += 1
    db.flush()
    # Makers exist now: the model takes the maker's canonical name, so the before_flush listener in
    # manufacturers.py links it to that maker instead of creating a duplicate.
    for name, model_def in sorted(plan.file_models.items()):
        if ("model", name) not in needed:
            continue
        state = plan.model_items[name].state
        canonical = plan.canonical(model_def.manufacturer)
        if state == "new":
            db.add(models.InstrumentModel(
                name=name,
                instrument_type=model_def.instrument_type,
                manufacturer=canonical,
                service_interval_months=model_def.service_interval_months,
            ))
            done["models_created"] += 1
        elif state == "different" and choices.models.get(name) == "replace":
            record = plan.db_models[name]
            record.manufacturer = canonical
            record.service_interval_months = model_def.service_interval_months
            # The instruments keep their own copy of the maker; the model is the source (as model_records.update_model).
            for unit in db.query(models.Instrument).filter(models.Instrument.model_id == record.id).all():
                unit.manufacturer = canonical
            done["replaced"] += 1
    db.flush()
    return done
