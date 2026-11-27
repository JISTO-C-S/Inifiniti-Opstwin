"""Validated public API inputs."""
import re
from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]
Password = Annotated[str, StringConstraints(min_length=12, max_length=128)]
Role = Literal["admin", "sales_manager", "sales", "project_manager", "finance_user", "department_manager", "hr_manager", "inventory_manager", "it_manager", "employee"]
Stage = Literal["New", "Contacted", "Won", "Lost"]
LeadAttention = Literal["overdue", "missing_followup", "unassigned", "ready_for_handoff"]
CustomerStatus = Literal["Prospect", "Active", "Inactive"]
Kind = Literal["Call", "Email", "Meeting", "Task"]
Currency = Literal["INR", "USD", "EUR", "GBP", "AED", "AUD", "CAD", "SGD"]


def normalize_email(value):
    value = value.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+", value) or len(value) > 254:
        raise ValueError("Enter a valid email address.")
    return value


def timestamp(value=None):
    return (value or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="microseconds")


def amount_minor(amount):
    return int(amount * 100)


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(Form):
    email: str
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]

    _email = field_validator("email")(normalize_email)


class Workspace(Form):
    organization: Name
    timezone: str = "Asia/Kolkata"
    currency: Currency = "INR"

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value):
        try:
            if value != "UTC" and ("/" not in value or value.startswith(("posix/", "right/"))):
                raise ValueError
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("Use an IANA time zone such as Asia/Kolkata.") from None
        return value


class Registration(Workspace):
    name: Name
    email: str
    password: Password

    _email = field_validator("email")(normalize_email)


class Switch(Form):
    organization_id: UUID


class Invite(Form):
    email: str
    role: Role

    _email = field_validator("email")(normalize_email)


class AcceptInvite(Form):
    token: Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{43}$")]
    name: Name | None = None
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class MemberUpdate(Form):
    role: Role
    active: bool


class CustomerInput(Form):
    name: Name
    contact: Short = ""
    email: str = ""
    phone: Short = ""
    industry: Short = ""
    status: CustomerStatus = "Prospect"
    notes: Notes = ""

    @field_validator("email")
    @classmethod
    def optional_email(cls, value):
        return normalize_email(value) if value.strip() else ""


class LeadFields(Form):
    title: Name
    stage: Stage = "New"
    source: Short = ""
    amount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=2)
    notes: Notes = ""


class LeadInput(LeadFields):
    customer_id: UUID | None = None
    customer: CustomerInput | None = None
    assigned_to: UUID | None = None

    @model_validator(mode="after")
    def one_customer(self):
        if (self.customer_id is None) == (self.customer is None):
            raise ValueError("Choose an existing customer or enter one new customer.")
        return self


class LeadUpdate(LeadFields):
    assigned_to: UUID | None = None


class FollowupDueDate(Form):
    due_at: datetime

    @field_validator("due_at")
    @classmethod
    def require_offset(cls, value):
        if value.utcoffset() is None:
            raise ValueError("Supply a time zone offset with the follow-up date.")
        return value


class FollowupInput(FollowupDueDate):
    title: Name
    kind: Kind = "Call"


class Completion(Form):
    note: Notes = ""


class ActivityInput(Form):
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class ProjectInput(Form):
    name: Name | None = None
    description: Notes = ""
    manager_id: UUID | None = None


class ProjectAssignment(Form):
    manager_id: UUID | None
