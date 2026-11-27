"""Workspace-scoped helpers used by the department modules."""
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated
from zoneinfo import ZoneInfo

from pydantic import Field

from .. import crm, platform
from ..models import timestamp
from ..security import PERMISSIONS

Money = Annotated[Decimal, Field(ge=0, max_digits=11, decimal_places=2)]
PositiveUnits = Annotated[int, Field(ge=1, le=1_000_000)]
Slice = Annotated[int, Field(ge=0, le=1_000_000)]
ADMIN = {"owner", "admin"}
HR = ADMIN | {"hr_manager"}
INVENTORY = ADMIN | {"inventory_manager"}
IT = ADMIN | {"it_manager"}


def local_today(tx, who):
    return datetime.now(ZoneInfo(platform.organization(tx, who)["timezone"])).date()


def iso_date(value: date | None):
    return value.isoformat() if value else None



def rows(tx, who, table, *, columns="*", where="1 = 1", params=(), order="id", offset=0, limit=60):
    # Callers supply fixed SQL identifiers and predicates. User values use bind parameters.
    return crm.page(tx, columns, f"FROM {table}", f"organization_id = ? AND ({where})",
                    (who.organization_id, *params), order, limit, offset)


def get(tx, who, table, key, label="Record"):
    return crm.found(tx.one(f"SELECT * FROM {table} WHERE organization_id = ? AND id = ?",
                            (who.organization_id, str(key))), label)


def add(tx, who, table, **values):
    key = crm.record_id()
    columns = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    tx.execute(f"INSERT INTO {table} (id, organization_id, {columns}) VALUES (?, ?, {marks})",
               (key, who.organization_id, *values.values()))
    return key


def update(tx, who, table, key, **values):
    assignments = ", ".join(f"{column} = ?" for column in values)
    tx.execute(f"UPDATE {table} SET {assignments} WHERE organization_id = ? AND id = ?",
               (*values.values(), who.organization_id, str(key)))


def member(tx, who, user_id):
    return crm.member_for(tx, who, user_id, PERMISSIONS)


def people(tx, who, query="", offset=0):
    value = crm.escaped_search(query)
    return crm.page(tx, "u.id, u.name, m.role", "FROM memberships m JOIN users u ON u.id = m.user_id",
                    "m.organization_id = ? AND m.active = 1 AND LOWER(u.name) LIKE ? ESCAPE '!'",
                    (who.organization_id, value), "u.name, u.id", 100, offset)


def notice(tx, who, recipient, title, message, route):
    if recipient:
        add(tx, who, "workspace_notices", recipient_id=str(recipient), title=title,
            message=message, route=route, created_at=timestamp())
