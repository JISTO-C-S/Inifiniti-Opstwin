"""Event-driven workspace automations and personal notifications."""
from typing import Literal
from uuid import UUID

from fastapi import HTTPException

from .. import crm
from ..models import Form, Name, timestamp
from .shared import ADMIN, INVENTORY, Slice, add, get, member, notice, rows, update

Event = Literal["Project created", "Sales order confirmed", "Purchase submitted", "Document submitted", "IT ticket opened"]
Action = Literal["Notify", "Assign project task", "Route approval"]
PROJECT_EVENTS = {"Project created", "Sales order confirmed"}
APPROVAL_EVENTS = {"Purchase submitted", "Document submitted"}


class Rule(Form):
    title: Name
    event: Event
    action: Action
    recipient_id: UUID


class Toggle(Form):
    active: bool


def dispatch(tx, who, event, key, title, route, *, project_id=None):
    """Run with the transaction that committed the business event."""
    rules = tx.all(
        """SELECT r.id, r.action, r.recipient_id, m.active, m.role FROM workflow_rules r
           JOIN memberships m ON m.organization_id = r.organization_id AND m.user_id = r.recipient_id
           WHERE r.organization_id = ? AND r.event = ? AND r.active = 1 ORDER BY r.action""",
        (who.organization_id, event),
    )
    reviewer = None
    for rule in rules:
        if tx.one("SELECT id FROM workflow_runs WHERE organization_id = ? AND rule_id = ? AND subject_id = ?",
                  (who.organization_id, rule["id"], key)):
            continue
        recipient = rule["recipient_id"]
        outcome = "Completed"
        if not rule["active"]:
            outcome = "Skipped: inactive recipient"
        elif rule["action"] == "Notify":
            notice(tx, who, recipient, event, title, route)
        elif rule["action"] == "Assign project task":
            if project_id:
                add(tx, who, "project_tasks", project_id=project_id, title=f"Review {title}"[:120],
                    notes=f"Created automatically after {event.lower()}.", status="Open",
                    assignee_id=recipient, created_at=timestamp())
                crm.activity(tx, who, "Project task created by workflow", str(project_id))
                notice(tx, who, recipient, "Project task assigned", title, f"planning?project={project_id}")
            else:
                outcome = "Skipped: no linked project"
        elif event == "Purchase submitted" and rule["role"] not in INVENTORY:
            outcome = "Skipped: reviewer lacks purchase access"
        elif recipient == who.user_id:
            outcome = "Skipped: reviewer is the submitter"
        else:
            reviewer = recipient
            notice(tx, who, recipient, "Approval requested", title, route)
        add(tx, who, "workflow_runs", rule_id=rule["id"], event=event, subject_id=key,
            outcome=outcome, created_at=timestamp())
    return reviewer



def convert_project(tx, who, lead_id, form):
    project, created = crm.convert(tx, who, lead_id, form)
    if created:
        dispatch(tx, who, "Project created", project["id"], project["name"],
                 f"planning?project={project['id']}", project_id=project["id"])
    return project, created

def rule_values(tx, who, form):
    member(tx, who, form.recipient_id)
    if ((form.action == "Assign project task" and form.event not in PROJECT_EVENTS)
            or (form.action == "Route approval" and form.event not in APPROVAL_EVENTS)):
        raise HTTPException(422, "Choose an action supported by this event.")
    return {"title": form.title, "event": form.event, "action": form.action, "recipient_id": str(form.recipient_id)}


def mount(api, Auth):
    @api.get("/suite/workflows/{section}", tags=["Workflow"])
    def workflow_index(section: Literal["rules", "runs"], auth: Auth, offset: Slice = 0):
        tx, who = auth
        crm.require(who.role in ADMIN)
        table = "workflow_rules" if section == "rules" else "workflow_runs"
        return rows(tx, who, table, order="title, id" if section == "rules" else "created_at DESC, id", offset=offset)

    @api.post("/suite/workflows/rules", status_code=201, tags=["Workflow"])
    def create_rule(form: Rule, auth: Auth):
        tx, who = auth
        crm.require(who.role in ADMIN)
        key = add(tx, who, "workflow_rules", **rule_values(tx, who, form), active=1)
        crm.activity(tx, who, "Workflow rule created", form.title)
        return get(tx, who, "workflow_rules", key)

    @api.put("/suite/workflows/rules/{key}", tags=["Workflow"])
    def edit_rule(key: UUID, form: Rule, auth: Auth):
        tx, who = auth
        crm.require(who.role in ADMIN)
        get(tx, who, "workflow_rules", key, "Workflow rule")
        update(tx, who, "workflow_rules", key, **rule_values(tx, who, form))
        crm.activity(tx, who, "Workflow rule edited", form.title)
        return get(tx, who, "workflow_rules", key)

    @api.patch("/suite/workflows/rules/{key}", tags=["Workflow"])
    def toggle_rule(key: UUID, form: Toggle, auth: Auth):
        tx, who = auth
        crm.require(who.role in ADMIN)
        rule = get(tx, who, "workflow_rules", key, "Workflow rule")
        update(tx, who, "workflow_rules", key, active=int(form.active))
        crm.activity(tx, who, "Workflow rule updated", rule["title"])
        return get(tx, who, "workflow_rules", key)

    @api.get("/suite/notices", tags=["Workflow"])
    def list_notices(auth: Auth, offset: Slice = 0):
        tx, who = auth
        return rows(tx, who, "workspace_notices", where="recipient_id = ?", params=(who.user_id,),
                    order="created_at DESC, id", offset=offset)

    @api.post("/suite/notices/read-all", tags=["Workflow"])
    def read_notices(auth: Auth):
        tx, who = auth
        tx.execute("UPDATE workspace_notices SET read_at = ? WHERE organization_id = ? AND recipient_id = ? AND read_at IS NULL",
                   (timestamp(), who.organization_id, who.user_id))
        return {"status": "read"}
