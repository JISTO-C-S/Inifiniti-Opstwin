"""IT asset register, support tickets and authenticated heartbeat monitoring."""
import hmac
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Header, HTTPException
from pydantic import Field

from .. import crm
from ..models import Form, Name, Notes, Short, timestamp
from ..security import token, token_hash
from .shared import IT, Slice, add, get, member, notice, rows, update
from .workflow import dispatch

AssetStatus = Literal["Available", "Assigned", "Maintenance", "Retired"]
TicketStatus = Literal["Open", "In progress", "Resolved", "Closed"]


class Asset(Form):
    asset_tag: Name
    name: Name
    category: Name
    serial_number: Short = ""
    assignee_id: UUID | None = None
    status: AssetStatus = "Available"


class Ticket(Form):
    title: Name
    details: Notes = ""
    asset_id: UUID | None = None
    priority: Literal["Low", "Normal", "High", "Urgent"] = "Normal"


class TicketUpdate(Form):
    status: TicketStatus
    assignee_id: UUID | None = None


class Monitor(Form):
    name: Name
    interval_seconds: int = Field(ge=30, le=86400)


class Heartbeat(Form):
    status: Literal["Healthy", "Degraded", "Down"] = "Healthy"


def asset_values(tx, who, form):
    values = form.model_dump()
    assignee = member(tx, who, form.assignee_id)
    if (form.status == "Assigned") != bool(assignee):
        raise HTTPException(422, "Assigned assets need an assignee. Clear the assignee for other asset statuses.")
    values["assignee_id"] = assignee
    return values


def state_of_monitor(record, now):
    if not record["last_seen"]:
        return "Awaiting signal"
    deadline = datetime.fromisoformat(record["last_seen"]) + timedelta(seconds=record["interval_seconds"] * 2)
    return "Stale" if now > deadline else record["signal"]


def mount(api, Auth, db):
    @api.get("/suite/it/{section}", tags=["IT"])
    def it_index(section: Literal["assets", "tickets", "monitors"], auth: Auth, offset: Slice = 0):
        tx, who = auth
        manager = who.role in IT
        if section == "monitors":
            crm.require(manager)
            result = rows(tx, who, "it_monitors", columns="id, name, interval_seconds, last_seen, signal",
                          order="name, id", offset=offset)
            now = datetime.now(timezone.utc)
            for row in result["items"]:
                row["status"] = state_of_monitor(row, now)
            return result
        where = "1 = 1" if manager else ("requester_id = ? OR assignee_id = ?" if section == "tickets" else "assignee_id = ?")
        params = () if manager else (who.user_id, who.user_id) if section == "tickets" else (who.user_id,)
        order = "updated_at DESC, id" if section == "tickets" else "name, id"
        return rows(tx, who, "it_" + section, where=where, params=params, order=order, offset=offset)

    @api.post("/suite/it/assets", status_code=201, tags=["IT"])
    def add_asset(form: Asset, auth: Auth):
        tx, who = auth
        crm.require(who.role in IT)
        key = add(tx, who, "it_assets", **asset_values(tx, who, form))
        crm.activity(tx, who, "IT asset added", form.asset_tag)
        return get(tx, who, "it_assets", key)

    @api.put("/suite/it/assets/{key}", tags=["IT"])
    def edit_asset(key: UUID, form: Asset, auth: Auth):
        tx, who = auth
        crm.require(who.role in IT)
        get(tx, who, "it_assets", key, "Asset")
        update(tx, who, "it_assets", key, **asset_values(tx, who, form))
        crm.activity(tx, who, "IT asset updated", str(key))
        return get(tx, who, "it_assets", key)

    @api.post("/suite/it/tickets", status_code=201, tags=["IT"])
    def add_ticket(form: Ticket, auth: Auth):
        tx, who = auth
        asset_id = None
        if form.asset_id:
            asset = get(tx, who, "it_assets", form.asset_id, "Asset")
            crm.require(who.role in IT or asset["assignee_id"] == who.user_id)
            asset_id = asset["id"]
        now = timestamp()
        key = add(tx, who, "it_tickets", title=form.title, details=form.details, priority=form.priority,
                  asset_id=asset_id, requester_id=who.user_id, status="Open", created_at=now, updated_at=now)
        dispatch(tx, who, "IT ticket opened", key, "An IT request is waiting", "it?tab=tickets")
        crm.activity(tx, who, "IT ticket opened", str(key))
        return get(tx, who, "it_tickets", key)

    @api.patch("/suite/it/tickets/{key}", tags=["IT"])
    def handle_ticket(key: UUID, form: TicketUpdate, auth: Auth):
        tx, who = auth
        current = get(tx, who, "it_tickets", key, "Ticket")
        if who.role in IT:
            assignee = (crm.member_for(tx, who, form.assignee_id, IT)
                        if "assignee_id" in form.model_fields_set else current["assignee_id"])
        else:
            crm.require(current["requester_id"] == who.user_id and current["status"] == "Resolved"
                        and form.status == "Closed" and form.assignee_id is None)
            assignee = current["assignee_id"]
        update(tx, who, "it_tickets", key, status=form.status, assignee_id=assignee, updated_at=timestamp())
        if assignee != current["assignee_id"]:
            notice(tx, who, assignee, "IT ticket assigned", current["title"], "it?tab=tickets")
        notice(tx, who, current["requester_id"], f"IT ticket {form.status.lower()}", current["title"], "it?tab=tickets")
        crm.activity(tx, who, "IT ticket updated", f"{key} · {form.status}")
        return get(tx, who, "it_tickets", key)

    @api.post("/suite/it/monitors", status_code=201, tags=["IT"])
    def add_monitor(form: Monitor, auth: Auth):
        tx, who = auth
        crm.require(who.role in IT)
        secret = token()
        key = add(tx, who, "it_monitors", name=form.name, interval_seconds=form.interval_seconds,
                  secret_hash=token_hash(secret))
        crm.activity(tx, who, "IT monitor added", form.name)
        return {"id": key, "token": secret, "path": f"/api/v1/suite/it/heartbeat/{who.organization_id}/{key}"}

    @api.post("/suite/it/monitors/{key}/rotate", tags=["IT"])
    def rotate_monitor(key: UUID, auth: Auth):
        tx, who = auth
        crm.require(who.role in IT)
        get(tx, who, "it_monitors", key, "Monitor")
        secret = token()
        update(tx, who, "it_monitors", key, secret_hash=token_hash(secret))
        crm.activity(tx, who, "IT monitor token rotated", str(key))
        return {"id": str(key), "token": secret, "path": f"/api/v1/suite/it/heartbeat/{who.organization_id}/{key}"}

    @api.post("/suite/it/heartbeat/{organization_id}/{key}", status_code=204, tags=["IT"])
    def receive_heartbeat(organization_id: UUID, key: UUID, form: Heartbeat,
                          credential: Annotated[str | None, Header(alias="X-OpsTwin-Heartbeat")] = None):
        organization = str(organization_id)
        if not credential or len(credential) != 43:
            raise HTTPException(401, "A valid monitor token is required.")
        digest = token_hash(credential)
        with db.transaction(write=True) as tx:
            tx.tenant(organization)
            monitor = tx.one("SELECT secret_hash FROM it_monitors WHERE organization_id = ? AND id = ?", (organization, str(key)))
            if not monitor or not hmac.compare_digest(monitor["secret_hash"], digest):
                raise HTTPException(401, "A valid monitor token is required.")
            tx.execute("""UPDATE it_monitors SET last_seen = ?, signal = ?
                          WHERE organization_id = ? AND id = ? AND secret_hash = ?""",
                       (timestamp(), form.status, organization, str(key), digest))
