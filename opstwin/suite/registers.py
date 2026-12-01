"""Scoped records, validation, and audited lifecycle changes for business registers."""
import json
import re
from dataclasses import asdict
from datetime import date, time
from decimal import Decimal, InvalidOperation
from typing import Annotated
from uuid import UUID

from fastapi import HTTPException, Query
from pydantic import Field

from .. import crm, platform
from ..models import Form, Name, Notes, normalize_email, timestamp
from .register_catalogue import REGISTERS
from .shared import Slice, add, local_today, member, notice, rows, update

TABLE = "business_records"
EVENTS = "business_record_events"
CANCEL = {"leave": "Rejected", "budgets": "Rejected", "facilities": "Cancelled", "requests": "Rejected"}
CLOSED = {"Rejected", "Cancelled"}


class RegisterEntry(Form):
    title: Name
    due_on: date | None = None
    details: dict[str, str | None] = Field(max_length=16)
    notes: Notes = ""


class RegisterDecision(Form):
    stage: Name
    reason: Notes = ""


def definition(who, register_key):
    config = crm.found(REGISTERS.get(register_key), "Register")
    crm.require(not config.roles or who.role in config.roles)
    return config


def visibility(who, config):
    if (config.self_service and who.role not in config.privileged) or who.role == "sales":
        return "author_id = ?", (who.user_id,)
    return "1 = 1", ()


def record(tx, who, key, config, record_id):
    scope, args = visibility(who, config)
    return crm.found(tx.one(
        f"SELECT * FROM {TABLE} WHERE organization_id = ? AND register_key = ? AND id = ? AND {scope}",
        (who.organization_id, key, str(record_id), *args),
    ))


def next_stages(who, key, config, row):
    stage = row["stage"]
    if stage in CLOSED or stage == config.stages[-1]:
        return []
    if config.privileged and who.role not in config.privileged:
        if key == "field-visits" and stage == "Planned":
            return ["Visited"]
        if config.self_service or stage != config.stages[0]:
            return []
    next_stage = config.stages[config.stages.index(stage) + 1]
    choices = [] if next_stage == "Approved" and who.user_id == row["author_id"] else [next_stage]
    if key in CANCEL and next_stage in {"Approved", "Scheduled"} and who.role in config.privileged:
        choices.append(CANCEL[key])
    return choices


def reference(tx, who, kind, value):
    if kind == "member":
        return member(tx, who, value)
    if kind == "org-unit":
        row = tx.one(f"SELECT id FROM {TABLE} WHERE organization_id = ? AND register_key = 'org-units' AND id = ?",
                     (who.organization_id, value))
    else:
        scope, args = crm.customer_scope(who)
        if who.role in {"finance_user", "department_manager"}:
            scope, args = "1 = 1", ()
        row = tx.one(
            f"SELECT c.id FROM customers c WHERE c.organization_id = ? AND c.id = ? AND c.archived_at IS NULL AND {scope}",
            (who.organization_id, value, *args),
        )
    if row is None:
        raise ValueError()
    return row["id"]


def validated_value(tx, who, spec, value):
    kind = spec.kind
    if not value:
        if spec.required:
            raise ValueError()
        return None
    if len(value) > 160 or any(ord(char) < 32 for char in value):
        raise ValueError()
    if kind == "date":
        return date.fromisoformat(value).isoformat()
    if kind == "time":
        if not re.fullmatch(r"\d{2}:\d{2}", value):
            raise ValueError()
        return time.fromisoformat(value).isoformat(timespec="minutes")
    if kind == "email":
        return normalize_email(value)
    if kind == "select" and value not in spec.options:
        raise ValueError()
    if kind in {"integer", "score"}:
        if not re.fullmatch(r"[0-9]{1,8}", value) or (kind == "score" and not 1 <= int(value) <= 5):
            raise ValueError()
        return str(int(value))
    if kind == "money":
        if not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,2})?", value):
            raise ValueError()
        return format(Decimal(value), ".2f")
    if kind in {"member", "org-unit", "customer"}:
        return reference(tx, who, kind, str(UUID(value)))
    return value


def validate(tx, who, key, config, form, record_id=None):
    if set(form.details) - {item.key for item in config.fields}:
        raise HTTPException(422, "The record contains an unknown field.")
    details = {}
    for spec in config.fields:
        try:
            value = (form.details.get(spec.key) or "").strip()
            details[spec.key] = validated_value(tx, who, spec, value)
        except (ValueError, InvalidOperation):
            raise HTTPException(422, f"Check the value for {spec.label}.") from None
    if key in {"leave", "budgets"} and details["end"] < details["start"]:
        raise HTTPException(422, "The end date must be on or after the start date.")
    if key == "shifts" and details["start"] == details["end"]:
        raise HTTPException(422, "Enter different shift start and end times.")
    if key == "subscriptions" and int(details["seats"]) < 1:
        raise HTTPException(422, "Enter at least one seat.")
    if key == "org-units":
        parent = details["parent"]
        seen = {record_id}
        while parent:
            if parent in seen:
                raise HTTPException(422, "The organisation hierarchy cannot contain a cycle.")
            seen.add(parent)
            row = tx.one(f"SELECT details FROM {TABLE} WHERE organization_id = ? AND id = ?", (who.organization_id, parent))
            parent = json.loads(row["details"]).get("parent") if row else None
    return details


def present(row, who, key, config, today):
    choices = next_stages(who, key, config, row)
    details = json.loads(row["details"])
    derived = {}
    if key == "budgets":
        for source, label in (("actual", "Actual variance"), ("forecast", "Forecast variance")):
            if details[source] is not None:
                derived[label] = format(Decimal(details[source]) - Decimal(details["plan"]), ".2f") + " " + row["currency"]
    if key == "risks":
        derived["Risk score"] = int(details["likelihood"]) * int(details["impact"])
    if key == "campaigns" and details["spent"] is not None and int(details["leads"] or 0):
        derived["Cost per lead"] = format(Decimal(details["spent"]) / int(details["leads"]), ".2f") + " " + row["currency"]
    terminal = row["stage"] in CLOSED or row["stage"] == config.stages[-1]
    can_edit = not terminal and (not config.privileged or who.role in config.privileged
                                 or row["stage"] == config.stages[0])
    if key in {"leave", "requests"} and row["stage"] == "Approved":
        can_edit = False
    return {**row, "details": details, "next_stages": choices, "can_edit": can_edit,
            "overdue": bool(not terminal and row["due_on"] and row["due_on"] < today), "metrics": derived}


def event(tx, who, key, record_id, action, reason=""):
    add(tx, who, EVENTS, record_id=record_id, actor_id=who.user_id, event=action,
        reason=reason, created_at=timestamp())
    crm.activity(tx, who, f"Business record {action.lower()}", f"{key} · {record_id}")


def mount(api, Auth):
    prefix = "/suite/registers"
    tags = ["Business registers"]

    @api.get(prefix, tags=tags)
    def catalogue(auth: Auth):
        _, who = auth
        return {"items": [
            {"id": key, "title": config.title, "record": config.record,
             "fields": [asdict(field) for field in config.fields],
             "stages": list(config.stages) + ([CANCEL[key]] if key in CANCEL else [])}
            for key, config in REGISTERS.items() if not config.roles or who.role in config.roles
        ]}

    @api.get(prefix + "/{key}/options/{kind}", tags=tags)
    def options(key: str, kind: str, auth: Auth, offset: Slice = 0):
        tx, who = auth
        config = definition(who, key)
        crm.require(any(field.kind == kind for field in config.fields))
        if kind == "org-unit":
            return rows(tx, who, TABLE, columns="id, title AS name", where="register_key = 'org-units'",
                        order="title, id", limit=100, offset=offset)
        if kind == "customer":
            scope, args = crm.customer_scope(who)
            if who.role in {"finance_user", "department_manager"}:
                scope, args = "1 = 1", ()
            return crm.page(tx, "c.id, c.name", "FROM customers c",
                            f"c.organization_id = ? AND c.archived_at IS NULL AND {scope}",
                            (who.organization_id, *args), "c.name, c.id", 100, offset)
        raise HTTPException(404, "Options are unavailable for this field.")

    @api.get(prefix + "/{key}", tags=tags)
    def listing(key: str, auth: Auth, offset: Slice = 0, q: Annotated[str, Query(max_length=160)] = "",
                stage: Annotated[str, Query(max_length=40)] = ""):
        tx, who = auth
        config = definition(who, key)
        scope, params = visibility(who, config)
        where = f"register_key = ? AND {scope}"
        args = (key, *params)
        if q.strip():
            where += " AND LOWER(title) LIKE ? ESCAPE '!'"
            args += (crm.escaped_search(q),)
        if stage:
            where += " AND stage = ?"
            args += (stage,)
        result = rows(tx, who, TABLE, where=where, params=args, offset=offset, limit=25,
                      order="updated_at DESC, id")
        today = local_today(tx, who).isoformat()
        result["items"] = [present(row, who, key, config, today) for row in result["items"]]
        return result

    @api.post(prefix + "/{key}", status_code=201, tags=tags)
    def create(key: str, auth: Auth, form: RegisterEntry):
        tx, who = auth
        config = definition(who, key)
        details = validate(tx, who, key, config, form)
        now = timestamp()
        record_id = add(tx, who, TABLE, register_key=key, title=form.title, stage=config.stages[0],
                        due_on=form.due_on.isoformat() if form.due_on else None, details=json.dumps(details),
                        notes=form.notes, currency=platform.organization(tx, who)["currency"],
                        author_id=who.user_id, created_at=now, updated_at=now)
        event(tx, who, key, record_id, "Created")
        return present(record(tx, who, key, config, record_id), who, key, config, local_today(tx, who).isoformat())

    @api.get(prefix + "/{key}/{record_id}", tags=tags)
    def detail(key: str, record_id: UUID, auth: Auth, offset: Slice = 0):
        tx, who = auth
        config = definition(who, key)
        item = present(record(tx, who, key, config, record_id), who, key, config, local_today(tx, who).isoformat())
        item["history"] = crm.page(
            tx, "e.event, e.reason, e.created_at, u.name AS actor",
            "FROM business_record_events e JOIN users u ON u.id = e.actor_id",
            "e.organization_id = ? AND e.record_id = ?",
            (who.organization_id, str(record_id)), "e.created_at DESC, e.id", 25, offset,
        )
        return item

    @api.put(prefix + "/{key}/{record_id}", tags=tags)
    def edit(key: str, record_id: UUID, auth: Auth, form: RegisterEntry):
        tx, who = auth
        config = definition(who, key)
        item = present(record(tx, who, key, config, record_id), who, key, config, local_today(tx, who).isoformat())
        crm.require(item["can_edit"])
        details = validate(tx, who, key, config, form, str(record_id))
        if key == "budgets" and item["stage"] == "Approved":
            changes = ("unit", "account", "start", "end", "plan")
            if any(details[field] != item["details"][field] for field in changes):
                raise HTTPException(409, "The approved budget baseline is locked. Update actual or forecast amounts.")
        update(tx, who, TABLE, record_id, title=form.title, due_on=form.due_on.isoformat() if form.due_on else None,
               details=json.dumps(details), notes=form.notes, updated_at=timestamp())
        event(tx, who, key, str(record_id), "Updated")
        return {"id": str(record_id)}

    @api.post(prefix + "/{key}/{record_id}/transition", tags=tags)
    def transition(key: str, record_id: UUID, auth: Auth, form: RegisterDecision):
        tx, who = auth
        config = definition(who, key)
        item = record(tx, who, key, config, record_id)
        crm.require(form.stage in next_stages(who, key, config, item), "This status change is unavailable.")
        if form.stage in CLOSED and not form.reason:
            raise HTTPException(422, "Enter a reason for this decision.")
        details = json.loads(item["details"])
        if key == "service" and form.stage == "Resolved" and not details["resolution"]:
            raise HTTPException(422, "Record a resolution before resolving the case.")
        if key == "field-visits" and form.stage == "Visited" and not details["result"]:
            raise HTTPException(422, "Record a visit outcome before completing the visit.")
        update(tx, who, TABLE, record_id, stage=form.stage, updated_at=timestamp())
        event(tx, who, key, str(record_id), form.stage, form.reason)
        if item["author_id"] != who.user_id:
            notice(tx, who, item["author_id"], f"{config.record.capitalize()} status changed",
                   f"{item['title']} is now {form.stage}.", f"registers?area={key}&record={record_id}")
        return {"id": str(record_id), "stage": form.stage}
