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
from .planning import scope as planning_scope
from .shared import HR, INVENTORY, IT, local_today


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

    @api.post("/suite/assistant", tags=["Assistant"])
    def ask_assistant(form: Question, auth: Auth):
        tx, who = auth
        data = summary(tx, who)
        generated = ollama_answer(form.question, data)
        return {"answer": generated or rule_answer(form.question, data), "source": "Ollama" if generated else "Workspace metrics",
                "recommendations": data["recommendations"], "generated_at": data["generated_at"]}
