"""Response schemas used by the OpenAPI contract."""
from typing import Generic, Literal, TypeVar
from uuid import UUID

from pydantic import BaseModel

from .models import Currency, CustomerInput, Kind, Role, Stage

Item = TypeVar("Item")
WorkspaceRole = Role | Literal["owner"]


class Page(BaseModel, Generic[Item]):
    items: list[Item]
    total: int
    limit: int
    offset: int


class Assignee(BaseModel):
    id: UUID
    name: str


class User(Assignee):
    email: str


class Assignees(BaseModel):
    items: list[Assignee]


class Organization(Assignee):
    timezone: str
    currency: Currency
    created_at: str


class Membership(Assignee):
    role: WorkspaceRole


class Profile(BaseModel):
    user: User
    workspace: Organization
    role: WorkspaceRole
    permissions: list[str]
    workspaces: list[Membership]


class Member(User):
    role: WorkspaceRole
    active: int
    created_at: str


class Invitation(BaseModel):
    id: UUID
    email: str
    role: Role
    created_at: str
    expires_at: str
    accepted_at: str | None
    revoked_at: str | None


class NewInvitation(BaseModel):
    id: UUID
    email: str
    role: Role
    expires_at: str
    join_path: str


class Team(BaseModel):
    members: list[Member]
    invitations: list[Invitation]
    role_options: list[Role]
    total: int
    invitations_total: int
    limit: int
    offset: int


class Customer(CustomerInput):
    id: UUID
    owner_id: UUID
    owner_name: str
    created_at: str
    updated_at: str


class Lead(BaseModel):
    id: UUID
    customer_id: UUID
    customer_name: str
    title: str
    stage: Stage
    source: str
    amount_minor: int
    currency: Currency
    assigned_to: UUID | None
    assignee_name: str | None
    notes: str
    created_at: str
    updated_at: str
    project_id: UUID | None
    next_followup_at: str | None


class Project(BaseModel):
    id: UUID
    lead_id: UUID
    customer_id: UUID
    name: str
    description: str
    status: str
    customer_name: str
    customer_contact: str
    customer_email: str
    customer_phone: str
    amount_minor: int
    currency: Currency
    manager_id: UUID | None
    manager_name: str | None
    created_at: str
    lead_title: str
    current_customer_name: str
    customer_archived: bool
    lead_archived: bool


class Followup(BaseModel):
    id: UUID
    customer_id: UUID
    lead_id: UUID | None
    title: str
    kind: Kind
    due_at: str
    completed_at: str | None
    completion_note: str | None
    created_at: str
    customer_name: str
    lead_title: str | None


class Event(BaseModel):
    id: UUID
    action: str
    detail: str
    created_at: str
    actor_name: str


class AuditPage(Page[Event]):
    finance_unavailable: bool = False


class RecordEvent(Event):
    customer_id: UUID
    lead_id: UUID | None


class StageTotal(BaseModel):
    stage: Stage
    count: int
    amount_minor: int


class LeadAttentionCounts(BaseModel):
    overdue: int
    missing_followup: int
    unassigned: int
    ready_for_handoff: int


class Dashboard(BaseModel):
    open_leads: int
    customers: int
    won: int
    lost: int
    overdue: int
    open_pipeline_amount_minor: int
    lead_attention: LeadAttentionCounts
    stages: list[StageTotal]
    currency: Currency
    upcoming: list[Followup]
    recent: list[Lead]
    projects: Page[Project]


class FieldError(BaseModel):
    field: str
    message: str


class InputError(BaseModel):
    detail: str
    errors: list[FieldError]
