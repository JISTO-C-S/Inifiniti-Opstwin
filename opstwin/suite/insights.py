"""Permission-scoped operating indicators, sales forecast and read-only assistant."""
import http.client
import json
import os
import re
from datetime import datetime, timezone
from typing import Annotated
from zoneinfo import ZoneInfo

from pydantic import StringConstraints

from .. import crm, platform
from ..models import Form, timestamp
from .documents import ACCESS as DOCUMENT_ACCESS
from .planning import scope as planning_scope
from .prospects import run_scope as prospect_scope
from .register_catalogue import REGISTERS
from .registers import visibility as register_scope
from .sales import ORDER_FROM
from .shared import ADMIN, HR, INVENTORY, IT, local_today


class Question(Form):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]


def count(tx, who, table, where="1 = 1", params=()):
    # All table names and filters come from this module.
    return tx.scalar(f"SELECT COUNT(*) FROM {table} WHERE organization_id = ? AND ({where})",
                     (who.organization_id, *params))


def boundary(now, delta, zone):
    shift = now.year * 12 + now.month - 1 + delta
    year, month = divmod(shift, 12)
    return datetime(year, month + 1, 1, tzinfo=zone)


def forecasting(tx, who, workspace):
    zone = ZoneInfo(workspace["timezone"])
    now = datetime.now(zone)
    lead_filter, arguments = crm.lead_scope(who)
    history = []
    for delta in range(-3, 0):
        start, end = boundary(now, delta, zone), boundary(now, delta + 1, zone)
        stats = tx.one(
            f"""SELECT COUNT(*) AS orders, COALESCE(SUM(o.total_minor), 0) AS total_minor
                FROM sales_orders o JOIN leads l ON l.organization_id = o.organization_id AND l.id = o.lead_id
                WHERE o.organization_id = ? AND o.currency = ? AND o.status IN ('Confirmed', 'Fulfilled')
                AND o.confirmed_at >= ? AND o.confirmed_at < ? AND {lead_filter}""",
            (who.organization_id, workspace["currency"], timestamp(start), timestamp(end), *arguments),
        )
        history.append({"month": start.strftime("%Y-%m"), "orders": stats["orders"], "total_minor": int(stats["total_minor"])})
    has_history = any(period["orders"] for period in history)
    return {"currency": workspace["currency"], "history": history, "next_month": boundary(now, 1, zone).strftime("%Y-%m"),
            "forecast_minor": sum(row["total_minor"] for row in history) // 3 if has_history else None,
            "method": "Average confirmed sales in the last three completed months, using the workspace currency."}


def summary(tx, who):
    today = local_today(tx, who).isoformat()
    scope, args = planning_scope(who)
    project_count = tx.scalar(f"SELECT COUNT(*) {crm.PROJECT_FROM} WHERE p.organization_id = ? AND {scope}",
                              (who.organization_id, *args))
    task_scope = "assignee_id = ?"
    task_args = (who.user_id,)
    if who.can("project.all"):
        task_scope, task_args = "1 = 1", ()
    elif who.can("project.assigned"):
        task_scope = """assignee_id = ? OR EXISTS (SELECT 1 FROM projects p WHERE p.organization_id = t.organization_id
                        AND p.id = t.project_id AND p.manager_id = ?)"""
        task_args = (who.user_id, who.user_id)
    overdue_tasks = count(tx, who, "project_tasks t", f"({task_scope}) AND status <> 'Completed' AND due_on < ?",
                          (*task_args, today))
    metrics = {
        "Visible projects": project_count,
        "Overdue tasks": overdue_tasks,
        "Unread notifications": count(tx, who, "workspace_notices", "recipient_id = ? AND read_at IS NULL", (who.user_id,)),
    }
    suggestions = []
    if overdue_tasks:
        suggestions.append({"text": f"Review {overdue_tasks} overdue task(s) and adjust deadlines or assignments.", "route": "planning"})
    if who.can("crm.write"):
        attention = crm.lead_attention_counts(tx, who, datetime.now(timezone.utc))
        metrics.update({"Leads with overdue follow-up": attention["overdue"], "Won leads awaiting handoff": attention["ready_for_handoff"]})
        if attention["overdue"]:
            suggestions.append({"text": "Reschedule overdue CRM follow-ups or record their outcomes.", "route": "leads?attention=overdue"})
        if attention["ready_for_handoff"]:
            suggestions.append({"text": "Create a project for a won lead so delivery can begin.", "route": "leads?attention=ready_for_handoff"})
    if who.role in HR:
        metrics["Active employees"] = count(tx, who, "hr_employees", "status = 'Active'")
        metrics["Open candidates"] = count(tx, who, "hr_candidates", "stage NOT IN ('Hired', 'Rejected')")
    if who.role in INVENTORY:
        pending = count(tx, who, "inv_purchases", "status = 'Submitted'")
        metrics["Purchases awaiting approval"] = pending
        reorder = tx.scalar("""SELECT COUNT(*) FROM inv_items i WHERE i.organization_id = ? AND i.reorder_level >
                               COALESCE((SELECT SUM(m.units) FROM inv_movements m WHERE m.organization_id = i.organization_id
                                   AND m.item_id = i.id), 0)""", (who.organization_id,))
        metrics["Items below reorder level"] = reorder
        if reorder:
            suggestions.append({"text": f"Review stock for {reorder} item(s) below their reorder level.", "route": "inventory?tab=stock"})
    if who.role in IT:
        tickets = count(tx, who, "it_tickets", "status IN ('Open', 'In progress')")
        metrics["Open IT tickets"] = tickets
        if tickets:
            suggestions.append({"text": "Triage the open tickets and assign ownership to available IT staff.", "route": "it?tab=tickets"})

    return {"generated_at": timestamp(), "metrics": metrics, "recommendations": suggestions,
            "sales_forecast": forecasting(tx, who, platform.organization(tx, who)) if who.can("crm.write") else None}


def workspace_overview(tx, who):
    from . import command, growth, runtime, specialist, strategy

    data = summary(tx, who)
    metrics = data["metrics"]
    today = local_today(tx, who).isoformat()
    ticket_scope, ticket_args = ("1 = 1", ()) if who.role in IT else (
        "(requester_id = ? OR assignee_id = ?)", (who.user_id, who.user_id),
    )
    sections = []

    def section(name, route, *figures):
        sections.append({"name": name, "route": route, "figures": dict(figures)})

    if who.role in strategy.LEADERS:
        section("Business strategy", "strategy",
                ("Approved objectives", count(tx, who, strategy.OBJECTIVES, "status = 'Approved'")),
                ("Active initiatives", count(tx, who, strategy.INITIATIVES, "status = 'Active'")),
                ("Overdue initiatives", count(tx, who, strategy.INITIATIVES, "status = 'Active' AND due_on < ?", (today,))))
    if who.role in command.MANAGERS:
        predicate, args = runtime.scope(who)
        section("Agent orchestration", "runtime",
                ("Awaiting approval", count(tx, who, runtime.RUNS, f"({predicate}) AND status = 'Awaiting approval' AND deadline > ?",
                                            (*args, timestamp()))),
                ("Blocked runs", count(tx, who, runtime.RUNS, f"({predicate}) AND status = 'Blocked' AND deadline > ?",
                                       (*args, timestamp()))),
                ("Completed runs", count(tx, who, runtime.RUNS, f"({predicate}) AND status = 'Completed'", args)))
    if growth.can_read(who, "deals"):
        figures = []
        for kind, stage, label in (("accounts", "Engaging", "Engaging accounts"), ("campaigns", "Published", "Published campaigns"),
                                   ("deals", "Negotiation", "Deals in negotiation"), ("partners", "Active", "Active partners")):
            if growth.can_read(who, kind):
                predicate, args = growth.scope(who, kind)
                figures.append((label, count(tx, who, growth.RECORDS, f"({predicate}) AND kind = ? AND stage = ?",
                                             (*args, kind, stage))))
        section("Growth agents", "growth", *figures)
    figures = []
    for kind, stage, label in (("tenders", "Final review", "Tenders in final review"), ("success", "Renewal", "Renewals in progress"),
                               ("products", "Published", "Published catalogue records"), ("cash", "Review", "Periods in review")):
        if specialist.allowed(who, kind):
            predicate, args = specialist.scope(who, kind)
            figures.append((label, count(tx, who, specialist.RECORDS, f"({predicate}) AND kind = ? AND stage = ?",
                                         (*args, kind, stage))))
    if figures:
        section("Specialist agents", "specialist", *figures)
    section("Project planning", "planning", ("Projects", metrics["Visible projects"]),
            ("Overdue tasks", metrics["Overdue tasks"]))
    if who.can("crm.write"):
        lead_scope, args = crm.lead_scope(who)
        orders = tx.one(f"""SELECT COUNT(*) AS total,
                        COUNT(CASE WHEN o.status IN ('Confirmed', 'Fulfilled') THEN 1 END) AS confirmed
                        {ORDER_FROM} WHERE o.organization_id = ? AND {lead_scope}""",
                        (who.organization_id, *args))
        section("Sales orders", "sales-orders", ("Orders", orders["total"]), ("Confirmed or fulfilled", orders["confirmed"]))
        scope, args = prospect_scope(who)
        runs = tx.one(f"""SELECT COUNT(CASE WHEN state = 'Awaiting approval' AND paused = 0 THEN 1 END) AS review,
                                    COUNT(CASE WHEN state = 'Meeting scheduled' THEN 1 END) AS meetings
                             FROM prospect_runs WHERE organization_id = ? AND {scope}""", (who.organization_id, *args))
        section("Prospect workflows", "prospects", ("Awaiting approval", runs["review"]),
                ("Meetings recorded", runs["meetings"]))
    if who.role in HR:
        section("HR & People", "people", ("Active employees", metrics["Active employees"]),
                ("Open candidates", metrics["Open candidates"]),
                ("Open attendance records", count(tx, who, "hr_attendance", "ended_at IS NULL")),
                ("Draft payroll runs", count(tx, who, "hr_payroll", "status = 'Draft'")))
    if who.role in INVENTORY:
        section("Inventory", "inventory", ("Items below reorder level", metrics["Items below reorder level"]),
                ("Purchases awaiting approval", metrics["Purchases awaiting approval"]))
    if who.role in ADMIN:
        section("Workflows", "workflows", ("Active rules", count(tx, who, "workflow_rules", "active = 1")),
                ("Recorded runs", count(tx, who, "workflow_runs")))
    section("Communication", "communication",
            ("Channels", count(tx, who, "team_channels")),
            ("Upcoming meetings", count(tx, who, "team_meetings", "cancelled = 0 AND starts_at >= ?", (timestamp(),))))
    section("Documents", "documents",
            ("Documents you can access", count(tx, who, "workspace_documents d", DOCUMENT_ACCESS, (who.user_id,) * 3)))
    section("IT management", "it", ("Open tickets", count(tx, who, "it_tickets",
            ticket_scope + " AND status IN ('Open', 'In progress')", ticket_args)))
    predicates = []
    register_args = []
    for key, config in REGISTERS.items():
        if not config.roles or who.role in config.roles:
            scope, args = register_scope(who, config)
            predicates.append(f"(register_key = ? AND {scope})")
            register_args.extend((key, *args))
    register_groups = tx.all(
        f"""SELECT register_key, stage, COUNT(*) AS total,
            COUNT(CASE WHEN due_on < ? THEN 1 END) AS overdue
            FROM business_records WHERE organization_id = ? AND ({" OR ".join(predicates) or "1 = 0"})
            GROUP BY register_key, stage""",
        (today, who.organization_id, *register_args),
    )
    register_count = sum(row["total"] for row in register_groups)
    overdue_registers = sum(row["overdue"] for row in register_groups
                            if row["stage"] not in {REGISTERS[row["register_key"]].stages[-1], "Rejected", "Cancelled"})
    section("Business registers", "registers", ("Visible records", register_count), ("Overdue records", overdue_registers))
    section("Notifications", "notices", ("Unread workspace notifications", metrics["Unread notifications"]))
    if who.can("team.read"):
        section("Team & access", "team", ("Active members", count(tx, who, "memberships", "active = 1")))
    forecast = data["sales_forecast"]
    return {"sections": sections, "forecast": forecast}


TOPICS = (
    (("project", "task", "deadline"), ("Visible projects", "Overdue tasks")),
    (("lead", "sale", "crm", "follow up", "follow-up"), ("Leads with overdue follow-up", "Won leads awaiting handoff")),
    (("staff", "hr", "employee", "candidate", "attendance", "payroll"), ("Active employees", "Open candidates")),
    (("inventory", "stock", "warehous", "purchase"), ("Purchases awaiting approval", "Items below reorder level")),
    (("ticket", "it", "monitor", "asset"), ("Open IT tickets",)),
    (("notification", "unread"), ("Unread notifications",)),
)


def rule_answer(text, data):
    text = text.lower()
    if "forecast" in text:
        estimate = data["sales_forecast"]
        if estimate and estimate["forecast_minor"] is not None:
            return (f"Estimated confirmed sales for {estimate['next_month']} are "
                    f"{estimate['currency']} {estimate['forecast_minor'] / 100:,.2f}. {estimate['method']}")
        return "A sales forecast needs confirmed order history and access to the sales pipeline."
    if any(term in text for term in ("recommend", "priorit", "next", "what should")):
        return " ".join(item["text"] for item in data["recommendations"]) or "The visible metrics show no priority action right now."
    matches = set()
    for aliases, keys in TOPICS:
        if any(re.search(r"\b" + re.escape(alias) + r"(?:\b|s\b|es\b|ing\b)", text) for alias in aliases):
            matches.update(keys)
    metrics = data["metrics"]
    selected = {key: value for key, value in metrics.items() if not matches or key in matches}
    if not selected:
        return "Your current workspace role does not provide data for that question."
    return " · ".join(f"{key}: {value}" for key, value in selected.items())


def ollama_answer(question, facts):
    model = os.environ.get("OPSTWIN_OLLAMA_MODEL", "").strip()
    if not model:
        return None
    connection = http.client.HTTPConnection("127.0.0.1", 11434, timeout=20)
    try:
        body = {
            "model": model, "stream": False,
            "messages": [
                {"role": "system", "content": "Answer using only these authorized aggregate workspace facts. "
                 "If the facts do not answer the question, say so. No actions are available. Facts: " + json.dumps(facts)},
                {"role": "user", "content": question},
            ],
            "options": {"num_predict": 220},
        }
        connection.request("POST", "/api/chat", json.dumps(body), {"Content-Type": "application/json"})
        response = connection.getresponse()
        if response.status == 200:
            data = json.loads(response.read(32768))
            content = data.get("message", {}).get("content", "").strip()
            return content[:4000] or None
    except (OSError, ValueError, TypeError, AttributeError, http.client.HTTPException):
        return None
    finally:
        connection.close()


def mount(api, Auth):
    @api.get("/suite/analytics", tags=["Analytics"])
    def workspace_analytics(auth: Auth):
        return summary(*auth)

    @api.get("/suite/workspace-overview", tags=["Analytics"])
    def get_workspace_overview(auth: Auth):
        return workspace_overview(*auth)

    @api.post("/suite/assistant", tags=["Assistant"])
    def ask_assistant(form: Question, auth: Auth):
        tx, who = auth
        data = summary(tx, who)
        generated = ollama_answer(form.question, data)
        return {"answer": generated or rule_answer(form.question, data), "source": "Ollama" if generated else "Workspace metrics",
                "recommendations": data["recommendations"], "generated_at": data["generated_at"]}
