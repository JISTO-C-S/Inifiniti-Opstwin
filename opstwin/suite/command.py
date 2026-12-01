"""Source-backed executive monitoring and governed management actions."""
import json
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from .. import crm, platform
from ..models import Form, Name, Notes, amount_minor, timestamp
from . import insights
from .shared import ADMIN, HR, INVENTORY, IT, Slice, add, get, local_today, member, notice, rows, update

ROOT = "/suite/command"
MANAGERS = ADMIN | {"sales_manager", "project_manager", "finance_user", "department_manager",
                    "hr_manager", "inventory_manager", "it_manager"}
CRM_MANAGERS = ADMIN | {"sales_manager"}
FINANCE = ADMIN | {"finance_user"}
# Metric label, source, traceable workspace view, threshold direction, roles with company-wide access.
METRICS = {
    "overdue_tasks": ("Overdue tasks", "Project task register", "planning", "at_most", CRM_MANAGERS),
    "assigned_overdue_tasks": ("Overdue tasks", "Assigned and managed project tasks", "planning", "at_most", {"project_manager"}),
    "overdue_leads": ("Leads with overdue follow-up", "CRM lead and follow-up registers", "leads?attention=overdue", "at_most", CRM_MANAGERS),
    "unhanded_wins": ("Won leads awaiting handoff", "CRM lead and project registers", "leads?attention=ready_for_handoff", "at_most", CRM_MANAGERS),
    "employees": ("Active employees", "HR employee register", "people?tab=employees", "at_least", HR),
    "low_stock": ("Items below reorder level", "Inventory register and stock movements", "inventory?tab=stock", "at_most", INVENTORY),
    "waiting_purchases": ("Purchases awaiting approval", "Purchase register", "inventory?tab=purchases", "at_most", INVENTORY),
    "open_it": ("Open IT tickets", "IT help desk", "it?tab=tickets", "at_most", IT),
    "budget_reviews": ("Budget entries awaiting approval", "Budget business register", "registers?area=budgets", "at_most", ADMIN | {"finance_user", "department_manager"}),
    "receivables": ("Outstanding receivables", "Finance invoice balances", "finance-invoices", "at_most", FINANCE),
}
ACTIONS = "command_actions"
EXCEPTIONS = "command_exceptions"


class Target(Form):
    metric: Name
    goal: Decimal
    tolerance: Decimal


class Action(Form):
    request_id: UUID
    title: Name
    brief: Notes = ""
    assignee_id: UUID
    priority: Literal["Normal", "High", "Urgent"] = "Normal"
    due_on: date
    exception_id: UUID | None = None


class Review(Form):
    decision: Literal["Approve", "Reject"]
    reason: Name


class Finish(Form):
    outcome: Notes


def check_manager(who):
    crm.require(who.role in MANAGERS)


def metric_unit(metric, workspace):
    return workspace["currency"] if metric == "receivables" else "count"


def value_for_unit(value, unit):
    if not value.is_finite() or value < 0 or value > Decimal("9999999999999"):
        raise HTTPException(422, "Enter a non-negative number within the supported range.")
    factor = 1 if unit == "count" else 100
    scaled = value * factor
    if scaled != scaled.to_integral_value():
        raise HTTPException(422, "Use whole counts or at most two decimal places for currency.")
    return int(scaled)


def format_value(value, unit):
    if value is None:
        return "Unavailable"
    return str(value) if unit == "count" else f"{unit} {Decimal(value) / 100:,.2f}"


def live_metrics(tx, who, finance):
    check_manager(who)
    workspace = platform.organization(tx, who)
    source = insights.summary(tx, who)
    metrics = source["metrics"]
    if who.role in METRICS["budget_reviews"][4]:
        metrics[METRICS["budget_reviews"][0]] = insights.count(
            tx, who, "business_records", "register_key = 'budgets' AND stage = 'Submitted'",
        )
    finance_at = None
    if finance and who.role in FINANCE:
        try:
            report = finance.command_metrics(tx, who)
            if report["currency"] == workspace["currency"]:
                raw = Decimal(report["kpis"]["totalOutstandingAmount"])
                if raw.is_finite() and raw >= 0 and raw * 100 == (raw * 100).to_integral_value() and raw < 10**13:
                    observed = datetime.fromisoformat(report["generatedAt"].replace("Z", "+00:00"))
                    if abs(datetime.now(timezone.utc) - observed) <= timedelta(minutes=5):
                        finance_at = timestamp(observed)
                        metrics[METRICS["receivables"][0]] = amount_minor(raw)
        except (HTTPException, KeyError, TypeError, AttributeError, ValueError, InvalidOperation, OverflowError):
            pass
    targets = {(row["metric"], row["unit"]): row for row in tx.all(
        "SELECT * FROM command_targets WHERE organization_id = ?", (who.organization_id,))}
    results = []
    for key, (name, origin, route, direction, roles) in METRICS.items():
        if who.role not in roles:
            continue
        unit = metric_unit(key, workspace)
        amount = metrics.get(name)
        target = targets.get((key, unit))
        goal = target["goal"] if target else None
        delta = amount - goal if amount is not None and target else None
        adverse = delta if direction == "at_most" or delta is None else -delta
        status = ("Unavailable" if amount is None else "No target" if adverse is None else
                  "Exception" if adverse > target["tolerance"] else "On track")
        results.append({"key": key, "name": name, "source": origin, "route": route, "unit": unit,
                        "actual": amount, "target": goal, "variance": delta, "direction": direction,
                        "tolerance": target["tolerance"] if target else None, "status": status,
                        "as_of": (finance_at if key == "receivables" else source["generated_at"]) if amount is not None else None})
    return results


def visible_keys(who):
    return {key for key, definition in METRICS.items() if who.role in definition[4]}


def action_scope(who):
    if who.role in ADMIN:
        return "1 = 1", ()
    return "(created_by = ? OR (assignee_id = ? AND status IN ('Assigned', 'Completed')))", (who.user_id, who.user_id)


def visible_actions(tx, who):
    scope, args = action_scope(who)
    return tx.all(f"""SELECT a.*, u.name AS assignee FROM {ACTIONS} a JOIN users u ON u.id = a.assignee_id
                       WHERE a.organization_id = ? AND {scope} ORDER BY a.created_at DESC, a.id""",
                  (who.organization_id, *args))


def elapsed_minutes(start, end):
    return round((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds() / 60, 1)


def avg(values):
    values = list(values)
    return round(sum(values) / len(values), 1) if values else None


def forecast_accuracy(tx, who):
    if who.role not in CRM_MANAGERS:
        return None
    workspace = platform.organization(tx, who)
    zone = ZoneInfo(workspace["timezone"])
    today = datetime.now(zone)
    amounts = []
    for shift in range(-4, 0):
        start, end = insights.boundary(today, shift, zone), insights.boundary(today, shift + 1, zone)
        row = tx.one("""SELECT COUNT(*) AS n, COALESCE(SUM(total_minor), 0) AS amount FROM sales_orders
                         WHERE organization_id = ? AND currency = ? AND status IN ('Confirmed', 'Fulfilled')
                         AND confirmed_at >= ? AND confirmed_at < ?""",
                     (who.organization_id, workspace["currency"], timestamp(start), timestamp(end)))
        amounts.append((row["n"], row["amount"]))
    if not all(n for n, _ in amounts) or not amounts[-1][1]:
        return None
    actual = Decimal(amounts[-1][1])
    expected = sum(Decimal(amount) for _, amount in amounts[:-1]) / 3
    return float(round(abs(expected - actual) / actual * 100, 1))


def report(tx, who, metrics, days):
    today = local_today(tx, who)
    samples = tx.all("""SELECT day, captured_at, payload FROM command_samples WHERE organization_id = ?
                       AND user_id = ? AND role = ? AND day >= ? ORDER BY day""",
                     (who.organization_id, who.user_id, who.role, (today - timedelta(days=days)).isoformat()))
    initial = {}
    if samples:
        initial = {entry["key"]: entry for entry in json.loads(samples[0]["payload"])}
    changes = []
    for current in metrics:
        baseline = initial.get(current["key"])
        if (baseline and baseline["unit"] == current["unit"] and baseline["actual"] is not None and current["actual"] is not None):
            changes.append({"name": current["name"], "source": current["source"], "route": current["route"],
                            "change": current["actual"] - baseline["actual"], "unit": current["unit"],
                            "baseline_at": samples[0]["captured_at"]})
    action_list = visible_actions(tx, who)
    conflicts = {}
    for row in action_list:
        if row["status"] == "Assigned" and row["priority"] in {"High", "Urgent"}:
            key = (row["assignee_id"], row["due_on"])
            conflicts.setdefault(key, []).append(row)
    capacity = [{"assignee": tasks[0]["assignee"], "due_on": tasks[0]["due_on"], "actions": [row["title"] for row in tasks]}
                for tasks in conflicts.values() if len(tasks) > 1]
    keys = visible_keys(who)
    exceptions = [row for row in tx.all(
        "SELECT * FROM command_exceptions WHERE organization_id = ? ORDER BY opened_at DESC, id",
        (who.organization_id,)) if row["metric"] in keys]
    start_day = (today - timedelta(days=days)).isoformat()
    zone = ZoneInfo(platform.organization(tx, who)["timezone"])
    assigned = [row for row in action_list if row["status"] in {"Assigned", "Completed"}]
    assigned_in_period = [row for row in assigned if
                          datetime.fromisoformat(row["decided_at"]).astimezone(zone).date().isoformat() >= start_day]
    completed = [row for row in assigned_in_period if row["completed_at"]]
    score = {
        "kpi_coverage_percent": round(100 * sum(row["actual"] is not None for row in metrics) / len(metrics)) if metrics else None,
        "closure_percent": round(100 * len(completed) / len(assigned_in_period)) if assigned_in_period else None,
        "decision_to_action_minutes": avg(elapsed_minutes(row["created_at"], row["decided_at"]) for row in assigned_in_period),
        "exception_resolution_minutes": avg(elapsed_minutes(row["opened_at"], row["resolved_at"])
                                            for row in exceptions if row["resolved_at"] and
                                            datetime.fromisoformat(row["resolved_at"]).astimezone(zone).date().isoformat() >= start_day),
        "forecast_backtest_error_percent": forecast_accuracy(tx, who),
    }
    return {"as_of": timestamp(), "metrics": metrics, "changes": changes, "sample_count": len(samples), "days": days,
            "conflicts": capacity, "score": score, "overdue_actions": sum(row["due_on"] < today.isoformat()
                for row in assigned if row["status"] == "Assigned"),
            "exceptions": [row for row in exceptions if not row["resolved_at"]][:50]}


def capture(tx, who, metrics):
    stamp = timestamp()
    tx.execute("""INSERT INTO command_samples (id, organization_id, user_id, role, day, captured_at, payload)
                  VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (organization_id, user_id, role, day)
                  DO UPDATE SET captured_at = excluded.captured_at, payload = excluded.payload""",
               (crm.record_id(), who.organization_id, who.user_id, who.role, local_today(tx, who).isoformat(),
                stamp, json.dumps(metrics)))
    for row in metrics:
        current = tx.one("""SELECT id FROM command_exceptions WHERE organization_id = ? AND metric = ?
                           AND unit = ? AND resolved_at IS NULL""",
                         (who.organization_id, row["key"], row["unit"]))
        if row["status"] == "Exception":
            values = {"actual": row["actual"], "goal": row["target"], "last_seen_at": stamp}
            if current:
                update(tx, who, EXCEPTIONS, current["id"], **values)
            else:
                add(tx, who, EXCEPTIONS, metric=row["key"], unit=row["unit"], opened_at=stamp, **values)
                crm.activity(tx, who, "KPI exception opened", row["name"])
        elif current and row["status"] == "On track":
            update(tx, who, EXCEPTIONS, current["id"], resolved_at=stamp)
            crm.activity(tx, who, "KPI exception resolved", row["name"])


def mount(api, Auth, finance):
    @api.get(ROOT + "/dashboard", tags=["Command Centre"])
    def dashboard(auth: Auth, days: Literal["1", "7"] = "7"):
        tx, who = auth
        return report(tx, who, live_metrics(tx, who, finance), int(days))

    @api.post(ROOT + "/collect", tags=["Command Centre"])
    def collect(auth: Auth):
        tx, who = auth
        metrics = live_metrics(tx, who, finance)
        capture(tx, who, metrics)
        return {"collected_at": timestamp()}

    @api.post(ROOT + "/ask", tags=["Command Centre"])
    def ask(form: insights.Question, auth: Auth):
        tx, who = auth
        check_manager(who)
        draft = re.fullmatch(r"(?:draft|propose) (?:an? )?(?:action|task)(?::| to)\s+(.+)", form.question, re.I)
        if draft:
            return {"answer": "Review the suggested title, select an assignee and enter a due date before submitting the proposal.",
                    "suggested_title": draft[1][:120], "sources": []}
        metrics = live_metrics(tx, who, finance)
        tokens = set(re.findall(r"[a-z]+", form.question.lower()))
        themes = {
            "finance": {"receivables", "budget_reviews"}, "sales": {"overdue_leads", "unhanded_wins"},
            "delivery": {"overdue_tasks", "assigned_overdue_tasks"}, "inventory": {"low_stock", "waiting_purchases"},
            "procurement": {"waiting_purchases"}, "hr": {"employees"}, "service": {"open_it"},
        }
        selected_keys = set().union(*(themes[token] for token in tokens & themes.keys()))
        exact = [metric for metric in metrics if metric["key"] in selected_keys or
                 set(re.findall(r"[a-z]+", metric["name"].lower())) & (tokens - {"is", "are", "how", "with", "the", "on", "below"})]
        exceptions = "exceptions" in tokens or "exception" in tokens or "bottlenecks" in tokens
        if not exact and exceptions:
            exact = [metric for metric in metrics if metric["status"] == "Exception"]
        if not exact:
            return {"answer": "No matching KPI is available to your role. Ask about project tasks, lead follow-ups, inventory, staffing, purchases, budget approvals, IT tickets or receivables.",
                    "sources": []}
        lines = []
        for row in exact:
            summary = f"{row['name']}: {format_value(row['actual'], row['unit'])}"
            if row["target"] is not None:
                bound = "maximum" if row["direction"] == "at_most" else "minimum"
                summary += f" · target {bound} {format_value(row['target'], row['unit'])}"
                if row["variance"] is not None:
                    summary += f" · actual minus target {format_value(row['variance'], row['unit'])}"
            lines.append(summary + f" · {row['status']}")
        return {"answer": "\n".join(lines), "sources": exact}

    @api.put(ROOT + "/target", tags=["Command Centre"])
    def set_target(form: Target, auth: Auth):
        tx, who = auth
        crm.require(who.role in ADMIN)
        if form.metric not in visible_keys(who) or form.metric == "assigned_overdue_tasks":
            raise HTTPException(422, "Choose a company KPI from the approved catalogue.")
        unit = metric_unit(form.metric, platform.organization(tx, who))
        goal, tolerance = value_for_unit(form.goal, unit), value_for_unit(form.tolerance, unit)
        tx.execute("""INSERT INTO command_targets VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                      ON CONFLICT (organization_id, metric, unit) DO UPDATE SET goal = excluded.goal,
                      tolerance = excluded.tolerance, updated_by = excluded.updated_by, updated_at = excluded.updated_at""",
                   (crm.record_id(), who.organization_id, form.metric, unit, goal, tolerance, who.user_id, timestamp()))
        crm.activity(tx, who, "Command KPI target updated", METRICS[form.metric][0])
        return {"metric": form.metric, "unit": unit}

    @api.get(ROOT + "/actions", tags=["Command Centre"])
    def actions(auth: Auth, offset: Slice = 0):
        tx, who = auth
        scope, args = action_scope(who)
        return crm.page(tx, "a.*, u.name AS assignee", f"FROM {ACTIONS} a JOIN users u ON u.id = a.assignee_id",
                        f"a.organization_id = ? AND {scope}", (who.organization_id, *args),
                        "a.created_at DESC, a.id", 25, offset)

    @api.get(ROOT + "/actions/{key}", tags=["Command Centre"])
    def action_detail(key: UUID, auth: Auth):
        tx, who = auth
        scope, args = action_scope(who)
        return crm.found(tx.one(f"""SELECT a.*, u.name AS assignee FROM {ACTIONS} a
                                     JOIN users u ON u.id = a.assignee_id
                                     WHERE a.organization_id = ? AND a.id = ? AND {scope}""",
                                (who.organization_id, str(key), *args)), "Management action")

    @api.post(ROOT + "/actions", status_code=201, tags=["Command Centre"])
    def propose(form: Action, auth: Auth):
        tx, who = auth
        check_manager(who)
        key = str(form.request_id)
        former = tx.one(f"SELECT * FROM {ACTIONS} WHERE organization_id = ? AND id = ?", (who.organization_id, key))
        if former:
            same = former["created_by"] == who.user_id and all(former[field] == value for field, value in {
                "title": form.title, "brief": form.brief, "assignee_id": str(form.assignee_id), "priority": form.priority,
                "due_on": form.due_on.isoformat(), "exception_id": str(form.exception_id) if form.exception_id else None,
            }.items())
            if not same:
                raise HTTPException(409, "This action request has already been used.")
            return {"id": key}
        if form.due_on < local_today(tx, who):
            raise HTTPException(422, "Choose a due date today or later.")
        member(tx, who, form.assignee_id)
        if form.exception_id:
            exception = get(tx, who, EXCEPTIONS, form.exception_id, "KPI exception")
            crm.require(exception["metric"] in visible_keys(who))
            if exception["resolved_at"]:
                raise HTTPException(409, "This exception has already resolved.")
        reviewers = tx.all("""SELECT user_id FROM memberships WHERE organization_id = ? AND active = 1
                              AND role IN ('owner','admin') AND user_id <> ?""", (who.organization_id, who.user_id))
        if not reviewers:
            raise HTTPException(409, "Add a second active owner or admin to review management actions.")
        tx.execute("""INSERT INTO command_actions (id,organization_id,created_by,assignee_id,title,brief,
                      due_on,priority,exception_id,status,created_at) VALUES (?,?,?,?,?,?,?,?,?,'Proposed',?)""",
                   (key, who.organization_id, who.user_id, str(form.assignee_id), form.title, form.brief,
                    form.due_on.isoformat(), form.priority, str(form.exception_id) if form.exception_id else None, timestamp()))
        for reviewer in reviewers:
            notice(tx, who, reviewer["user_id"], "Management action needs approval", form.title, "command?tab=actions")
        crm.activity(tx, who, "Management action proposed", form.title)
        return {"id": key}

    @api.post(ROOT + "/actions/{key}/review", tags=["Command Centre"])
    def review(key: UUID, form: Review, auth: Auth):
        tx, who = auth
        crm.require(who.role in ADMIN)
        action = get(tx, who, ACTIONS, key, "Management action")
        crm.require(who.user_id != action["created_by"], "A separate owner or admin must review the proposal.")
        if action["status"] != "Proposed":
            raise HTTPException(409, "This proposal already has a decision.")
        assigned = form.decision == "Approve"
        if assigned:
            member(tx, who, action["assignee_id"])
            if action["due_on"] < local_today(tx, who).isoformat():
                raise HTTPException(409, "The due date has passed. Reject the proposal and create a new one.")
        state = "Assigned" if assigned else "Rejected"
        update(tx, who, ACTIONS, key, status=state, decided_by=who.user_id, decided_at=timestamp(), decision=form.reason)
        notice(tx, who, action["created_by"], "Management action " + state.lower(), action["title"], "command?tab=actions")
        if assigned and action["assignee_id"] != action["created_by"]:
            notice(tx, who, action["assignee_id"], "Management action assigned · due " + action["due_on"],
                   action["title"], "command?tab=actions")
        crm.activity(tx, who, "Management action " + state.lower(), action["title"])
        return {"status": state}

    @api.post(ROOT + "/actions/{key}/complete", tags=["Command Centre"])
    def complete(key: UUID, form: Finish, auth: Auth):
        tx, who = auth
        action = get(tx, who, ACTIONS, key, "Management action")
        if who.role not in ADMIN and (action["assignee_id"] != who.user_id or action["status"] not in {"Assigned", "Completed"}):
            raise HTTPException(404, "Management action not found.")
        if not form.outcome:
            raise HTTPException(422, "Record the outcome before closing the action.")
        if action["status"] == "Completed":
            return {"status": "Completed"}
        if action["status"] != "Assigned":
            raise HTTPException(409, "Only an approved and assigned action can be closed.")
        update(tx, who, ACTIONS, key, status="Completed", completed_at=timestamp(), outcome=form.outcome)
        crm.activity(tx, who, "Management action completed", action["title"])
        notice(tx, who, action["created_by"], "Management action completed", action["title"], "command?tab=actions")
        return {"status": "Completed"}

    @api.post(ROOT + "/actions/{key}/remind", tags=["Command Centre"])
    def remind(key: UUID, auth: Auth):
        tx, who = auth
        remind_action(tx, who, str(key))
        return {"status": "Assigned"}


def check_reminder(tx, who, key):
    action = get(tx, who, ACTIONS, key, "Management action")
    crm.require(who.role in ADMIN or who.user_id == action["created_by"])
    if action["status"] != "Assigned":
        raise HTTPException(409, "Only an open assigned action can be reminded.")
    member(tx, who, action["assignee_id"])
    return action


def remind_action(tx, who, key):
    action = check_reminder(tx, who, key)
    route = f"command?tab=actions&action={key}"
    cutoff = timestamp(datetime.now(timezone.utc) - timedelta(hours=1))
    params = (who.organization_id, action["assignee_id"], route, cutoff)
    lookup = """SELECT id FROM workspace_notices WHERE organization_id = ? AND recipient_id = ?
                AND route = ? AND created_at >= ? ORDER BY created_at DESC LIMIT 1"""
    saved = tx.one(lookup, params)
    if not saved:
        title = "Management action reminder · due " + action["due_on"]
        notice(tx, who, action["assignee_id"], title, action["title"], route)
        crm.activity(tx, who, "Management action reminder sent", action["title"])
        saved = tx.one(lookup, params)
    if not saved:
        raise RuntimeError("Reminder verification failed")
    return {"action_id": key, "notice_id": saved["id"], "route": route}
