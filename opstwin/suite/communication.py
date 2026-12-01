"""Workspace chat channels and video meeting schedules."""
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import HTTPException
from pydantic import AwareDatetime, field_validator

from .. import crm
from ..models import Form, Name, Notes, timestamp
from .shared import ADMIN, PositiveUnits, Slice, add, get, rows, update


class Channel(Form):
    name: Name
    description: Notes = ""


class ChatMessage(Form):
    body: Notes

    @field_validator("body")
    @classmethod
    def nonempty(cls, value):
        if not value:
            raise ValueError("Type a message.")
        return value


class Meeting(Form):
    title: Name
    starts_at: AwareDatetime
    duration_minutes: PositiveUnits
    join_url: str = ""

    @field_validator("join_url")
    @classmethod
    def check_join_url(cls, value):
        if not value:
            return value
        parsed = urlsplit(value)
        if (len(value) > 1000 or parsed.scheme != "https" or not parsed.hostname or
                parsed.username is not None or any(char.isspace() for char in value)):
            raise ValueError("Use an HTTPS video meeting link.")
        return value

    @field_validator("duration_minutes")
    @classmethod
    def duration(cls, value):
        if value > 480:
            raise ValueError("Enter a duration of up to eight hours.")
        return value


def save_meeting(tx, who, form):
    key = crm.record_id()
    link = form.join_url or f"https://meet.jit.si/InfinitiOpsTwin-{key}"
    tx.execute("""INSERT INTO team_meetings (id, organization_id, title, starts_at, host_id, join_url, duration_minutes)
                  VALUES (?, ?, ?, ?, ?, ?, ?)""",
               (key, who.organization_id, form.title, timestamp(form.starts_at), who.user_id, link, form.duration_minutes))
    crm.activity(tx, who, "Meeting scheduled", form.title)
    return get(tx, who, "team_meetings", key)


def mount(api, Auth):
    @api.get("/suite/communication/channels", tags=["Communication"])
    def channels(auth: Auth, offset: Slice = 0):
        tx, who = auth
        return rows(tx, who, "team_channels", order="name, id", offset=offset)

    @api.post("/suite/communication/channels", status_code=201, tags=["Communication"])
    def add_channel(form: Channel, auth: Auth):
        tx, who = auth
        crm.require(who.role in ADMIN or who.role == "department_manager")
        key = add(tx, who, "team_channels", **form.model_dump())
        crm.activity(tx, who, "Communication channel created", form.name)
        return get(tx, who, "team_channels", key)

    @api.get("/suite/communication/channels/{key}/messages", tags=["Communication"])
    def messages(key: UUID, auth: Auth, offset: Slice = 0):
        tx, who = auth
        get(tx, who, "team_channels", key, "Channel")
        return crm.page(tx, "m.id, m.body, m.created_at, u.name AS author",
                        "FROM team_messages m JOIN users u ON u.id = m.user_id",
                        "m.organization_id = ? AND m.channel_id = ?", (who.organization_id, str(key)),
                        "m.created_at DESC, m.id", 60, offset)

    @api.post("/suite/communication/channels/{key}/messages", status_code=201, tags=["Communication"])
    def send_message(key: UUID, form: ChatMessage, auth: Auth):
        tx, who = auth
        channel = get(tx, who, "team_channels", key, "Channel")
        item = add(tx, who, "team_messages", channel_id=channel["id"], user_id=who.user_id,
                   body=form.body, created_at=timestamp())
        crm.activity(tx, who, "Channel message posted", channel["name"])
        return get(tx, who, "team_messages", item)

    @api.get("/suite/communication/meetings", tags=["Communication"])
    def meetings(auth: Auth, offset: Slice = 0):
        tx, who = auth
        return rows(tx, who, "team_meetings", order="cancelled, starts_at DESC, id", offset=offset)

    @api.post("/suite/communication/meetings", status_code=201, tags=["Communication"])
    def schedule_meeting(form: Meeting, auth: Auth):
        tx, who = auth
        return save_meeting(tx, who, form)

    @api.post("/suite/communication/meetings/{key}/cancel", tags=["Communication"])
    def cancel_meeting(key: UUID, auth: Auth):
        tx, who = auth
        meeting = get(tx, who, "team_meetings", key, "Meeting")
        crm.require(meeting["host_id"] == who.user_id or who.role in ADMIN)
        update(tx, who, "team_meetings", key, cancelled=1)
        crm.activity(tx, who, "Meeting cancelled", str(key))
        return {"status": "cancelled"}
