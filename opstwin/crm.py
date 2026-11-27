"""Tenant-scoped CRM queries and transactional project handoff."""
from uuid import uuid4

from fastapi import HTTPException

from .models import amount_minor, timestamp
from .security import PROJECT_ROLES, SALES_ROLES


def require(allowed, message="You do not have permission for this action."):
    if not allowed:
        raise HTTPException(403, message)


def found(row, label="Record"):
    if row is None:
        raise HTTPException(404, f"{label} not found in this workspace.")
    return row


def record_id():
    return str(uuid4())


def activity(tx, who, action, detail="", customer_id=None, lead_id=None):
    tx.execute(
        "INSERT INTO activity (id, organization_id, customer_id, lead_id, actor_id, action, detail, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (record_id(), who.organization_id, customer_id, lead_id, who.user_id, action, detail, timestamp()),
    )


def member_for(tx, who, user_id, allowed_roles):
    if user_id is None:
        return None
    member = tx.one(
        "SELECT role, active FROM memberships WHERE organization_id = ? AND user_id = ?",
        (who.organization_id, str(user_id)),
    )
    if member is None or not member["active"] or member["role"] not in allowed_roles:
        raise HTTPException(422, "Select an active team member with the correct role.")
    return str(user_id)


def lead_scope(who, alias="l"):
    if who.can("crm.all"):
        return "1 = 1", ()
    if who.can("crm.assigned"):
        return f"{alias}.assigned_to = ?", (who.user_id,)
    return "1 = 0", ()


def customer_scope(who, alias="c"):
    if who.can("crm.all"):
        return "1 = 1", ()
    if who.can("crm.assigned"):
        return (
            f"""({alias}.owner_id = ? OR EXISTS (
                SELECT 1 FROM leads scoped WHERE scoped.organization_id = {alias}.organization_id
                AND scoped.customer_id = {alias}.id AND scoped.archived_at IS NULL AND scoped.assigned_to = ?
            ))""",
            (who.user_id, who.user_id),
        )
    return "1 = 0", ()


def project_scope(who):
    if who.can("project.all"):
        return "1 = 1", ()
    if who.can("project.assigned"):
        return "p.manager_id = ?", (who.user_id,)
    if who.can("project.own"):
        return "l.assigned_to = ?", (who.user_id,)
    return "1 = 0", ()


def escaped_search(value):
    return "%" + value.strip().lower().replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"


CUSTOMER_VIEW = """c.id, c.name, c.contact, c.email, c.phone, c.industry, c.status, c.notes,
    c.owner_id, c.created_at, c.updated_at, u.name AS owner_name"""
CUSTOMER_FROM = "FROM customers c JOIN users u ON u.id = c.owner_id"
NEXT_FOLLOWUP = """(SELECT MIN(f.due_at) FROM followups f WHERE f.organization_id = l.organization_id
    AND f.lead_id = l.id AND f.completed_at IS NULL)"""
OPEN_LEAD = "l.stage IN ('New', 'Contacted')"
LEAD_ATTENTION = {
    "overdue": f"{OPEN_LEAD} AND {NEXT_FOLLOWUP} < ?",
    "missing_followup": f"{OPEN_LEAD} AND {NEXT_FOLLOWUP} IS NULL",
    "unassigned": f"{OPEN_LEAD} AND l.assigned_to IS NULL",
    "ready_for_handoff": "l.stage = 'Won' AND p.id IS NULL",
}
LEAD_VIEW = f"""l.id, l.customer_id, l.title, l.stage, l.source, l.amount_minor, l.currency,
    l.assigned_to, l.notes, l.created_at, l.updated_at, c.name AS customer_name, u.name AS assignee_name,
    p.id AS project_id, {NEXT_FOLLOWUP} AS next_followup_at"""
LEAD_FROM = """FROM leads l JOIN customers c ON c.organization_id = l.organization_id AND c.id = l.customer_id
    LEFT JOIN users u ON u.id = l.assigned_to
    LEFT JOIN projects p ON p.organization_id = l.organization_id AND p.lead_id = l.id"""
PROJECT_VIEW = """p.id, p.lead_id, p.customer_id, p.name, p.description, p.status, p.customer_name,
    p.customer_contact, p.customer_email, p.customer_phone, p.amount_minor, p.currency, p.manager_id,
    p.created_at, u.name AS manager_name, l.title AS lead_title, c.name AS current_customer_name,
    CASE WHEN c.archived_at IS NULL THEN 0 ELSE 1 END AS customer_archived,
    CASE WHEN l.archived_at IS NULL THEN 0 ELSE 1 END AS lead_archived"""
PROJECT_FROM = """FROM projects p
    JOIN leads l ON l.organization_id = p.organization_id AND l.id = p.lead_id
    JOIN customers c ON c.organization_id = p.organization_id AND c.id = p.customer_id
    LEFT JOIN users u ON u.id = p.manager_id"""


def page(tx, columns, source, where, params, order, limit, offset):
    total = tx.scalar(f"SELECT COUNT(*) {source} WHERE {where}", params)
    items = tx.all(
        f"SELECT {columns} {source} WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
        (*params, limit, offset),
    )
    return {"items": items, "total": total, "limit": limit, "offset": offset}


def customers(tx, who, q, status, limit, offset):
    scope, args = customer_scope(who)
    where = f"c.organization_id = ? AND c.archived_at IS NULL AND {scope}"
    params = (who.organization_id, *args)
    if status:
        where += " AND c.status = ?"
        params += (status,)
    if q:
        fields = ("c.name", "c.contact", "c.email", "c.phone", "c.industry")
        where += " AND (" + " OR ".join(f"LOWER({x}) LIKE ? ESCAPE '!'" for x in fields) + ")"
        params += (escaped_search(q),) * len(fields)
    return page(tx, CUSTOMER_VIEW, CUSTOMER_FROM, where, params, "c.updated_at DESC, c.id", limit, offset)


def customer(tx, who, customer_id):
    scope, args = customer_scope(who)
    return found(tx.one(
        f"SELECT {CUSTOMER_VIEW} {CUSTOMER_FROM} WHERE c.organization_id = ? AND c.id = ? "
        f"AND c.archived_at IS NULL AND {scope}",
        (who.organization_id, str(customer_id), *args),
    ), "Customer")


def create_customer(tx, who, form):
    require(who.can("crm.write"))
    key, now = record_id(), timestamp()
    tx.execute(
        """INSERT INTO customers (id, organization_id, name, contact, email, phone, industry, status,
           notes, owner_id, created_by, updated_by, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (key, who.organization_id, form.name, form.contact, form.email, form.phone, form.industry,
         form.status, form.notes, who.user_id, who.user_id, who.user_id, now, now),
    )
    activity(tx, who, "Customer added", form.name, key)
    return customer(tx, who, key)


def update_customer(tx, who, customer_id, form):
    current = customer(tx, who, customer_id)
    require(who.can("crm.all") or current["owner_id"] == who.user_id)
    tx.execute(
        """UPDATE customers SET name = ?, contact = ?, email = ?, phone = ?, industry = ?, status = ?,
           notes = ?, updated_by = ?, updated_at = ? WHERE organization_id = ? AND id = ?""",
        (form.name, form.contact, form.email, form.phone, form.industry, form.status, form.notes,
         who.user_id, timestamp(), who.organization_id, current["id"]),
    )
    activity(tx, who, "Customer updated", form.name, current["id"])
    return customer(tx, who, customer_id)


def archive_customer(tx, who, customer_id):
    current = customer(tx, who, customer_id)
    key = current["id"]
    if not who.can("crm.all"):
        require(current["owner_id"] == who.user_id)
        other = tx.scalar(
            "SELECT COUNT(*) FROM leads WHERE organization_id = ? AND customer_id = ?"
            " AND archived_at IS NULL AND (assigned_to IS NULL OR assigned_to <> ?)",
            (who.organization_id, key, who.user_id),
        )
        require(not other, "A CRM manager must delete a customer with leads owned by other team members.")
    now = timestamp()
    tx.execute(
        "UPDATE leads SET archived_at = ?, updated_at = ?, updated_by = ?"
        " WHERE organization_id = ? AND customer_id = ? AND archived_at IS NULL",
        (now, now, who.user_id, who.organization_id, key),
    )
    tx.execute(
        "UPDATE customers SET archived_at = ?, updated_at = ?, updated_by = ? WHERE organization_id = ? AND id = ?",
        (now, now, who.user_id, who.organization_id, key),
    )
    activity(tx, who, "Customer deleted", current["name"], key)


def active_lead_scope(who):
    scope, args = lead_scope(who)
    return (f"l.organization_id = ? AND l.archived_at IS NULL AND c.archived_at IS NULL AND {scope}",
            (who.organization_id, *args))


def lead_attention_counts(tx, who, now):
    where, params = active_lead_scope(who)
    counts = ", ".join(f"COUNT(CASE WHEN {condition} THEN 1 END) AS {key}"
                       for key, condition in LEAD_ATTENTION.items())
    return tx.one(f"SELECT {counts} {LEAD_FROM} WHERE {where}", (timestamp(now), *params))


def leads(tx, who, q, stage, assignee, limit, offset, *, attention=None):
    where, params = active_lead_scope(who)
    if stage == "Open":
        where += f" AND {OPEN_LEAD}"
    elif stage:
        where += " AND l.stage = ?"
        params += (stage,)
    if assignee == "unassigned":
        where += " AND l.assigned_to IS NULL"
    elif assignee:
        where += " AND l.assigned_to = ?"
        params += (str(assignee),)
    if q:
        where += """ AND (LOWER(l.title) LIKE ? ESCAPE '!' OR LOWER(c.name) LIKE ? ESCAPE '!'
                           OR LOWER(COALESCE(u.name, '')) LIKE ? ESCAPE '!')"""
        params += (escaped_search(q),) * 3
    if attention:
        where += f" AND {LEAD_ATTENTION[attention]}"
    if attention == "overdue":
        params += (timestamp(),)
    order = "next_followup_at, l.id" if attention == "overdue" else "l.updated_at DESC, l.id"
    return page(tx, LEAD_VIEW, LEAD_FROM, where, params, order, limit, offset)


def lead(tx, who, lead_id):
    scope, args = lead_scope(who)
    return found(tx.one(
        f"SELECT {LEAD_VIEW} {LEAD_FROM} WHERE l.organization_id = ? AND l.id = ?"
        f" AND l.archived_at IS NULL AND c.archived_at IS NULL AND {scope}",
        (who.organization_id, str(lead_id), *args),
    ), "Lead")


def create_lead(tx, who, form, currency):
    require(who.can("crm.write"))
    if who.can("lead.assign"):
        assigned = member_for(tx, who, form.assigned_to, SALES_ROLES)
    else:
        require(form.assigned_to is None or str(form.assigned_to) == who.user_id, "Only managers can reassign leads.")
        assigned = who.user_id
    account = customer(tx, who, form.customer_id) if form.customer_id else create_customer(tx, who, form.customer)
    key, now = record_id(), timestamp()
    tx.execute(
        """INSERT INTO leads (id, organization_id, customer_id, title, stage, source, amount_minor,
           currency, assigned_to, notes, created_by, updated_by, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (key, who.organization_id, account["id"], form.title, form.stage, form.source, amount_minor(form.amount),
         currency, assigned, form.notes, who.user_id, who.user_id, now, now),
    )
    result = lead(tx, who, key)
    activity(tx, who, "Lead created", f"{form.title} · {form.stage}", account["id"], key)
    if assigned:
        activity(tx, who, "Lead assigned", result["assignee_name"], account["id"], key)
    return result


def update_lead(tx, who, lead_id, form):
    current = lead(tx, who, lead_id)
    key, account = current["id"], current["customer_id"]
    if current["project_id"] and form.stage != "Won":
        raise HTTPException(409, "A lead linked to a project must stay Won.")
    assigned = current["assigned_to"]
    if "assigned_to" in form.model_fields_set and (str(form.assigned_to) if form.assigned_to else None) != assigned:
        require(who.can("lead.assign"), "Only managers can reassign leads.")
        assigned = member_for(tx, who, form.assigned_to, SALES_ROLES)
    tx.execute(
        """UPDATE leads SET title = ?, stage = ?, source = ?, amount_minor = ?, notes = ?, assigned_to = ?,
           updated_by = ?, updated_at = ? WHERE organization_id = ? AND id = ?""",
        (form.title, form.stage, form.source, amount_minor(form.amount), form.notes, assigned,
         who.user_id, timestamp(), who.organization_id, key),
    )
    result = lead(tx, who, key)
    if current["stage"] != form.stage:
        activity(tx, who, "Lead stage changed", f"{current['stage']} → {form.stage}", account, key)
    if current["assigned_to"] != assigned:
        activity(tx, who, "Lead reassigned", result["assignee_name"] or "Unassigned", account, key)
    if any(current[field] != result[field] for field in ("title", "source", "amount_minor", "notes")):
        activity(tx, who, "Lead updated", form.title, account, key)
    return result


def archive_lead(tx, who, lead_id):
    current = lead(tx, who, lead_id)
    now = timestamp()
    tx.execute(
        "UPDATE leads SET archived_at = ?, updated_at = ?, updated_by = ? WHERE organization_id = ? AND id = ?",
        (now, now, who.user_id, who.organization_id, current["id"]),
    )
    activity(tx, who, "Lead deleted", current["title"], current["customer_id"], current["id"])


def followup_scope(who):
    allowed_customer, customer_args = customer_scope(who)
    allowed_lead, lead_args = lead_scope(who)
    scope = (f"c.archived_at IS NULL AND ((f.lead_id IS NULL AND {allowed_customer}) OR "
             f"(f.lead_id IS NOT NULL AND l.archived_at IS NULL AND {allowed_lead}))")
    return scope, (*customer_args, *lead_args)


FOLLOWUP_VIEW = """f.id, f.customer_id, f.lead_id, f.title, f.kind, f.due_at, f.completed_at,
    f.completion_note, f.created_at, c.name AS customer_name, l.title AS lead_title"""
FOLLOWUP_FROM = """FROM followups f
    JOIN customers c ON c.organization_id = f.organization_id AND c.id = f.customer_id
    LEFT JOIN leads l ON l.organization_id = f.organization_id AND l.id = f.lead_id"""


def followups(tx, who, state, limit, offset, customer_id=None, lead_id=None):
    scope, args = followup_scope(who)
    where = f"f.organization_id = ? AND {scope}"
    params = (who.organization_id, *args)
    if customer_id:
        where += " AND f.customer_id = ?"
        params += (customer_id,)
    if lead_id:
        where += " AND f.lead_id = ?"
        params += (lead_id,)
    if state == "Completed":
        where += " AND f.completed_at IS NOT NULL"
    elif state in ("Open", "Overdue"):
        where += " AND f.completed_at IS NULL"
        if state == "Overdue":
            where += " AND f.due_at < ?"
            params += (timestamp(),)
    return page(
        tx, FOLLOWUP_VIEW, FOLLOWUP_FROM, where, params,
        "CASE WHEN f.completed_at IS NULL THEN 0 ELSE 1 END, f.due_at, f.id", limit, offset,
    )


def timeline(tx, who, customer_id, lead_id, limit, offset):
    where = "a.organization_id = ? AND a.customer_id = ?"
    params = (who.organization_id, customer_id)
    if lead_id:
        where += " AND a.lead_id = ?"
        params += (lead_id,)
    elif not who.can("crm.all"):
        scope, args = lead_scope(who)
        where += f" AND (a.lead_id IS NULL OR (l.id IS NOT NULL AND {scope}))"
        params += args
    return page(
        tx, "a.id, a.action, a.detail, a.created_at, a.customer_id, a.lead_id, u.name AS actor_name",
        """FROM activity a JOIN users u ON u.id = a.actor_id
           LEFT JOIN leads l ON l.organization_id = a.organization_id AND l.id = a.lead_id""",
        where, params, "a.created_at DESC, a.id", limit, offset,
    )


def add_followup(tx, who, form, customer_id, lead_id=None):
    key, due = record_id(), timestamp(form.due_at)
    tx.execute(
        """INSERT INTO followups (id, organization_id, customer_id, lead_id, title, kind, due_at, created_by,
           created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (key, who.organization_id, customer_id, lead_id, form.title, form.kind, due, who.user_id, timestamp()),
    )
    activity(tx, who, "Follow-up scheduled", form.title, customer_id, lead_id)
    return get_followup(tx, who, key)


def get_followup(tx, who, followup_id):
    scope, args = followup_scope(who)
    return found(tx.one(
        f"SELECT {FOLLOWUP_VIEW} {FOLLOWUP_FROM} WHERE f.organization_id = ? AND f.id = ? AND {scope}",
        (who.organization_id, str(followup_id), *args),
    ), "Follow-up")


def complete_followup(tx, who, followup_id, note):
    current = get_followup(tx, who, followup_id)
    if current["completed_at"] is None:
        tx.execute(
            "UPDATE followups SET completed_at = ?, completion_note = ? WHERE organization_id = ? AND id = ?",
            (timestamp(), note, who.organization_id, current["id"]),
        )
        description = f"{current['title']} · {note}" if note else current["title"]
        activity(tx, who, "Follow-up completed", description, current["customer_id"], current["lead_id"])
    return get_followup(tx, who, followup_id)


def reschedule_followup(tx, who, followup_id, due_at):
    current = get_followup(tx, who, followup_id)
    if current["completed_at"] is not None:
        raise HTTPException(409, "This follow-up is already complete.")
    due = timestamp(due_at)
    if due == current["due_at"]:
        return current
    tx.execute("UPDATE followups SET due_at = ? WHERE organization_id = ? AND id = ?",
               (due, who.organization_id, current["id"]))
    activity(tx, who, "Follow-up rescheduled", f"{current['title']} · {current['due_at']} → {due}",
             current["customer_id"], current["lead_id"])
    return get_followup(tx, who, followup_id)


def projects(tx, who, limit, offset):
    scope, args = project_scope(who)
    return page(
        tx, PROJECT_VIEW, PROJECT_FROM, f"p.organization_id = ? AND {scope}", (who.organization_id, *args),
        "p.created_at DESC, p.id", limit, offset,
    )


def project(tx, who, project_id):
    scope, args = project_scope(who)
    return found(tx.one(
        f"SELECT {PROJECT_VIEW} {PROJECT_FROM} WHERE p.organization_id = ? AND p.id = ? AND {scope}",
        (who.organization_id, str(project_id), *args),
    ), "Project")


def convert(tx, who, lead_id, form):
    current = lead(tx, who, lead_id)
    if current["project_id"]:
        return project(tx, who, current["project_id"]), False
    if current["stage"] != "Won":
        raise HTTPException(409, "Mark the lead Won before creating its project.")
    if form.manager_id:
        require(who.can("lead.assign"), "Only managers can assign a project manager during handoff.")
    manager = member_for(tx, who, form.manager_id, PROJECT_ROLES)
    account = customer(tx, who, current["customer_id"])
    key, now = record_id(), timestamp()
    name = form.name or current["title"]
    tx.execute(
        """INSERT INTO projects (id, organization_id, lead_id, customer_id, name, description, customer_name,
           customer_contact, customer_email, customer_phone, amount_minor, currency, manager_id, created_by, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (key, who.organization_id, current["id"], account["id"], name, form.description,
         account["name"], account["contact"], account["email"], account["phone"],
         current["amount_minor"], current["currency"], manager, who.user_id, now),
    )
    if account["status"] != "Active":
        tx.execute(
            "UPDATE customers SET status = 'Active', updated_at = ?, updated_by = ? WHERE organization_id = ? AND id = ?",
            (now, who.user_id, who.organization_id, account["id"]),
        )
        activity(tx, who, "Customer activated", account["name"], account["id"], current["id"])
    tx.execute("UPDATE leads SET updated_at = ?, updated_by = ? WHERE organization_id = ? AND id = ?",
               (now, who.user_id, who.organization_id, current["id"]))
    activity(tx, who, "Project created", name, account["id"], current["id"])
    return project(tx, who, key), True


def assign_project(tx, who, project_id, manager_id):
    require(who.can("lead.assign"))
    current = project(tx, who, project_id)
    manager = member_for(tx, who, manager_id, PROJECT_ROLES)
    if manager == current["manager_id"]:
        return current
    tx.execute("UPDATE projects SET manager_id = ? WHERE organization_id = ? AND id = ?",
               (manager, who.organization_id, current["id"]))
    result = project(tx, who, project_id)
    activity(tx, who, "Project manager changed", result["manager_name"] or "Unassigned",
             current["customer_id"], current["lead_id"])
    return result
