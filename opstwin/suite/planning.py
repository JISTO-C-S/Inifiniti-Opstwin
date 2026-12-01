"""Project deadlines, milestones, task assignments and resource allocations."""
from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import Field

from .. import crm
from ..models import Form, Name, Notes, timestamp
from .shared import Slice, add, get, iso_date, member, notice, rows, update


class Schedule(Form):
    deadline: date | None


class Milestone(Form):
    title: Name
    due_on: date
    status: Literal["Open", "Completed"] = "Open"


class Task(Form):
    title: Name
    notes: Notes = ""
    due_on: date | None = None
    assignee_id: UUID | None = None
    milestone_id: UUID | None = None


class Progress(Form):
    status: Literal["Open", "In progress", "Completed"]


class Resource(Form):
    user_id: UUID
    responsibility: Name
    planned_hours: int = Field(ge=1, le=10_000)


def scope(who):
    crm_scope, crm_args = crm.project_scope(who)
    engaged = """EXISTS (SELECT 1 FROM project_tasks t WHERE t.organization_id = p.organization_id AND t.project_id = p.id
                   AND t.assignee_id = ?) OR EXISTS (SELECT 1 FROM project_resources r
                   WHERE r.organization_id = p.organization_id AND r.project_id = p.id AND r.user_id = ?)"""
    return f"({crm_scope} OR {engaged})", (*crm_args, who.user_id, who.user_id)


def project(tx, who, key):
    allowed, params = scope(who)
    return crm.found(tx.one(
        f"SELECT p.id, p.name, p.deadline, p.manager_id {crm.PROJECT_FROM} WHERE p.organization_id = ? AND p.id = ? AND {allowed}",
        (who.organization_id, str(key), *params),
    ), "Project")


def manager(who, record):
    return who.can("project.all") or record["manager_id"] == who.user_id


def milestone_check(tx, who, project_id, milestone_id):
    if milestone_id:
        item = get(tx, who, "project_milestones", milestone_id, "Milestone")
        if item["project_id"] != project_id:
            raise HTTPException(422, "Select a milestone from this project.")


def mount(api, Auth):
    @api.get("/suite/planning", tags=["Project planning"])
    def project_list(auth: Auth, offset: Slice = 0):
        tx, who = auth
        permitted, params = scope(who)
        return crm.page(tx, "p.id, p.name, p.deadline, u.name AS manager_name", crm.PROJECT_FROM,
                        f"p.organization_id = ? AND {permitted}", (who.organization_id, *params),
                        "p.name, p.id", 60, offset)

    @api.get("/suite/planning/{key}/milestone-options", tags=["Project planning"])
    def milestone_options(key: UUID, auth: Auth):
        tx, who = auth
        record = project(tx, who, key)
        return rows(tx, who, "project_milestones", columns="id, title", where="project_id = ?",
                    params=(record["id"],), order="title, id", limit=100)

    @api.get("/suite/planning/{key}/{section}", tags=["Project planning"])
    def plan_view(key: UUID, section: Literal["tasks", "milestones", "resources"], auth: Auth, offset: Slice = 0):
        tx, who = auth
        record = project(tx, who, key)
        manages = manager(who, record)
        conditions = "project_id = ?"
        params = (record["id"],)
        if section in {"tasks", "resources"} and not manages:
            conditions += " AND " + ("assignee_id" if section == "tasks" else "user_id") + " = ?"
            params += (who.user_id,)
        ordering = {"tasks": "due_on, title, id", "milestones": "due_on, id", "resources": "responsibility, id"}
        data = rows(tx, who, "project_" + section, where=conditions, params=params,
                    order=ordering[section], offset=offset)
        return {**data, "project": record, "manage": manages}

    @api.patch("/suite/planning/{key}", tags=["Project planning"])
    def update_deadline(key: UUID, form: Schedule, auth: Auth):
        tx, who = auth
        record = project(tx, who, key)
        crm.require(manager(who, record))
        update(tx, who, "projects", key, deadline=iso_date(form.deadline))
        crm.activity(tx, who, "Project deadline updated", record["name"])
        return project(tx, who, key)

    @api.post("/suite/planning/{key}/milestones", status_code=201, tags=["Project planning"])
    def create_milestone(key: UUID, form: Milestone, auth: Auth):
        tx, who = auth
        record = project(tx, who, key)
        crm.require(manager(who, record))
        item = add(tx, who, "project_milestones", project_id=record["id"], title=form.title,
                   due_on=form.due_on.isoformat(), status=form.status)
        crm.activity(tx, who, "Project milestone created", f"{record['name']} · {form.title}")
        return get(tx, who, "project_milestones", item)

    @api.put("/suite/planning/{key}/milestones/{item}", tags=["Project planning"])
    def edit_milestone(key: UUID, item: UUID, form: Milestone, auth: Auth):
        tx, who = auth
        record = project(tx, who, key)
        crm.require(manager(who, record))
        milestone_check(tx, who, record["id"], item)
        update(tx, who, "project_milestones", item, title=form.title, due_on=form.due_on.isoformat(), status=form.status)
        crm.activity(tx, who, "Project milestone updated", f"{record['name']} · {form.title}")
        return get(tx, who, "project_milestones", item)

    @api.post("/suite/planning/{key}/tasks", status_code=201, tags=["Project planning"])
    def create_task(key: UUID, form: Task, auth: Auth):
        tx, who = auth
        record = project(tx, who, key)
        crm.require(manager(who, record))
        milestone_check(tx, who, record["id"], form.milestone_id)
        assignee = member(tx, who, form.assignee_id)
        item = add(tx, who, "project_tasks", project_id=record["id"], title=form.title, notes=form.notes,
                   due_on=iso_date(form.due_on), milestone_id=str(form.milestone_id) if form.milestone_id else None,
                   assignee_id=assignee, status="Open", created_at=timestamp())
        notice(tx, who, assignee, "Project task assigned", form.title, f"planning?project={record['id']}")
        crm.activity(tx, who, "Project task created", f"{record['name']} · {form.title}")
        return get(tx, who, "project_tasks", item)

    @api.put("/suite/planning/{key}/tasks/{item}", tags=["Project planning"])
    def edit_task(key: UUID, item: UUID, form: Task, auth: Auth):
        tx, who = auth
        record = project(tx, who, key)
        current = get(tx, who, "project_tasks", item, "Task")
        crm.require(manager(who, record) and current["project_id"] == record["id"])
        milestone_check(tx, who, record["id"], form.milestone_id)
        assignee = member(tx, who, form.assignee_id)
        update(tx, who, "project_tasks", item, title=form.title, notes=form.notes, due_on=iso_date(form.due_on),
               milestone_id=str(form.milestone_id) if form.milestone_id else None, assignee_id=assignee)
        if assignee != current["assignee_id"]:
            notice(tx, who, assignee, "Project task assigned", form.title, f"planning?project={record['id']}")
        crm.activity(tx, who, "Project task updated", f"{record['name']} · {form.title}")
        return get(tx, who, "project_tasks", item)

    @api.patch("/suite/planning/{key}/tasks/{item}", tags=["Project planning"])
    def task_progress(key: UUID, item: UUID, form: Progress, auth: Auth):
        tx, who = auth
        record = project(tx, who, key)
        current = get(tx, who, "project_tasks", item, "Task")
        crm.require(current["project_id"] == record["id"] and (manager(who, record) or current["assignee_id"] == who.user_id))
        if current["status"] != form.status:
            update(tx, who, "project_tasks", item, status=form.status)
            crm.activity(tx, who, "Project task status updated", f"{current['title']} · {form.status}")
        return get(tx, who, "project_tasks", item)

    @api.put("/suite/planning/{key}/resources", tags=["Project planning"])
    def allocate_resource(key: UUID, form: Resource, auth: Auth):
        tx, who = auth
        record = project(tx, who, key)
        crm.require(manager(who, record))
        member(tx, who, form.user_id)
        tx.execute("""INSERT INTO project_resources (id, organization_id, project_id, user_id, responsibility, planned_hours)
                      VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (organization_id, project_id, user_id)
                      DO UPDATE SET responsibility = excluded.responsibility, planned_hours = excluded.planned_hours""",
                   (crm.record_id(), who.organization_id, record["id"], str(form.user_id), form.responsibility,
                    form.planned_hours))
        notice(tx, who, form.user_id, "Project resource allocated", record["name"], f"planning?project={record['id']}")
        crm.activity(tx, who, "Project resource allocation saved", record["name"])
        return {"status": "allocated"}

    @api.delete("/suite/planning/{key}/resources/{item}", status_code=204, tags=["Project planning"])
    def release_resource(key: UUID, item: UUID, auth: Auth):
        tx, who = auth
        record = project(tx, who, key)
        crm.require(manager(who, record))
        result = tx.execute("DELETE FROM project_resources WHERE organization_id = ? AND project_id = ? AND id = ?",
                   (who.organization_id, record["id"], str(item)))
        if result.rowcount:
            crm.activity(tx, who, "Project resource released", record["name"])
