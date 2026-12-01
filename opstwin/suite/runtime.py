"""Bounded execution for approved, in-process workspace workflows."""
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import Field

from .. import crm
from ..models import Form, Name, timestamp
from . import command, strategy
from .shared import ADMIN, Slice, add, get, notice, update

ROOT = "/suite/runtime"
RUNS = "runtime_runs"
EVENTS = "runtime_events"
POLICY = "runtime_policy"
RETRY_LIMIT = 2
TERMINAL = {"Completed", "Failed", "Stopped", "Rejected", "Expired", "Budget exceeded"}
WORKFLOWS = {
    "kpi_snapshot": {
        "label": "Collect KPI snapshot",
        "requests": ("collect kpis", "collect kpi snapshot", "refresh command centre"),
        "steps": (("Validate KPI source access", "Command Centre"), ("Capture and verify KPIs", "Command Centre")),
        "approval": False,
    },
    "management_reminder": {
        "label": "Remind management action assignee",
        "requests": ("remind management action assignee", "remind assignee"),
        "steps": (("Validate approved action", "Command Centre"), ("Deliver and verify reminder", "Command Centre")),
        "approval": False,
    },
    "initiative_activation": {
        "label": "Activate strategic initiative",
        "requests": ("activate initiative", "activate strategic initiative", "assign strategic initiative"),
        "steps": (("Validate proposal and dependencies", "Strategy"), ("Assign and verify initiative", "Strategy")),
        "approval": True,
    },
}
LOGGER = logging.getLogger(__name__)


class Request(Form):
    request_id: UUID
    request: Name
    initiative_id: UUID | None = None
    action_id: UUID | None = None
    step_limit: Annotated[int, Field(ge=1, le=6)] = 4
    timeout_minutes: Annotated[int, Field(ge=1, le=1440)] = 60


class Review(Form):
    decision: Literal["Approve", "Reject"]
    reason: Name


class Advance(Form):
    expected_steps: Annotated[int, Field(ge=0, le=6)]


class RuntimePause(Form):
    paused: bool


class Policy(Form):
    enabled: bool


def classify(request):
    intent = " ".join(re.findall(r"[a-z]+", request.casefold()))
    for key, definition in WORKFLOWS.items():
        if intent in definition["requests"]:
            return key
    raise HTTPException(422, "Use a request from the workflow catalogue.")


def scope(who):
    command.check_manager(who)
    if who.role in ADMIN:
        return "1 = 1", ()
    return "requester_id = ?", (who.user_id,)


def visible(tx, who, key):
    predicate, values = scope(who)
    return crm.found(tx.one(f"SELECT * FROM {RUNS} WHERE organization_id = ? AND id = ? AND {predicate}",
                            (who.organization_id, str(key), *values)), "Run")


def policy_enabled(tx, who):
    row = tx.one(f"SELECT enabled FROM {POLICY} WHERE organization_id = ?", (who.organization_id,))
    return row is None or bool(row["enabled"])


def expire_or_budget(tx, who, run):
    if timestamp() >= run["deadline"]:
        return finish(tx, who, run, "Expired", "The run reached its deadline.")
    if run["steps_used"] >= run["step_limit"]:
        return finish(tx, who, run, "Budget exceeded", "The step budget is exhausted.")
    return None


def trace(tx, who, run_id, step, agent, outcome, detail):
    sequence = tx.scalar(f"SELECT COUNT(*) FROM {EVENTS} WHERE organization_id = ? AND run_id = ?",
                         (who.organization_id, run_id)) + 1
    add(tx, who, EVENTS, run_id=run_id, actor_id=who.user_id, sequence=sequence, step=step, agent=agent,
        outcome=outcome, detail=detail, created_at=timestamp())


def finish(tx, who, run, status, detail, result=None, **values):
    update(tx, who, RUNS, run["id"], status=status, finished_at=timestamp(),
           result=json.dumps(result) if result is not None else None, **values)
    trace(tx, who, run["id"], "Close run", "Runtime", status, detail)
    crm.activity(tx, who, "Orchestration run " + status.lower(), WORKFLOWS[run["workflow"]]["label"])
    return {"status": status}


def advance(tx, who, run):
    if run["status"] not in {"Ready", "Blocked"}:
        raise HTTPException(409, "Only ready or blocked runs can advance.")
    crm.require(who.user_id == run["requester_id"], "The original requester must advance this run.")
    if terminal := expire_or_budget(tx, who, run):
        return terminal
    if run["paused"] or not policy_enabled(tx, who):
        raise HTTPException(409, "Runtime execution is paused.")
    if who.role != run["requester_role"]:
        trace(tx, who, run["id"], "Authorise requester", "Runtime", "Policy denied", "Requester role changed.")
        return finish(tx, who, run, "Failed", "The requester's role changed. Submit a new run.")
    step, agent = WORKFLOWS[run["workflow"]]["steps"][run["cursor"]]
    attempt = run["steps_used"] + 1
    requires_review = WORKFLOWS[run["workflow"]]["approval"]
    tx.execute("SAVEPOINT runtime_step")
    try:
        if tx.postgres:
            remaining = (datetime.fromisoformat(run["deadline"]) - datetime.now(timezone.utc)).total_seconds()
            tx.execute("SELECT set_config('statement_timeout', ?, true)", (str(max(1, min(5000, int(remaining * 1000)))),))
        strategy_run = run["workflow"] == "initiative_activation"
        result = None
        if strategy_run:
            strategy.authorise(who)
            if run["cursor"] == 0:
                strategy.check_initiative(tx, who, run["subject_id"])
            else:
                crm.member_for(tx, who, run["approver_id"], ADMIN)
                result = strategy.activate(tx, who, run["subject_id"], run["id"])
        elif run["workflow"] == "management_reminder":
            if run["cursor"] == 0:
                command.check_reminder(tx, who, run["subject_id"])
            else:
                result = command.remind_action(tx, who, run["subject_id"])
        elif run["cursor"] != 0:
            # Interactive Finance has its own external service and is outside this local executor.
            metrics = command.live_metrics(tx, who, None)
            snapshot = [metric for metric in metrics if metric["key"] != "receivables"]
            if not any(metric["actual"] is not None and metric["as_of"] for metric in snapshot):
                raise HTTPException(409, "No local KPI source was available to verify.")
            result = {"metric_count": sum(metric["actual"] is not None for metric in snapshot),
                      "captured_at": timestamp(), "metrics": snapshot, "scope": "Local KPI sources"}
        if timestamp() >= run["deadline"]:
            raise TimeoutError
        if tx.postgres:
            tx.execute("SELECT set_config('statement_timeout', '0', true)")
    except Exception as error:
        tx.execute("ROLLBACK TO SAVEPOINT runtime_step")
        tx.execute("RELEASE SAVEPOINT runtime_step")
        retryable = isinstance(error, TimeoutError) or getattr(error, "sqlstate", None) in {"40001", "40P01", "57014"}
        detail = (str(error.detail) if isinstance(error, HTTPException) else
                  "Temporary execution failure." if retryable else "Execution failed verification or encountered an internal error.")
        if not isinstance(error, HTTPException) and not retryable:
            LOGGER.exception("Runtime step failed for run %s", run["id"])
        trace(tx, who, run["id"], step, agent, "Retryable" if retryable else "Failed", detail)
        if timestamp() >= run["deadline"]:
            return finish(tx, who, run, "Expired", "The run reached its deadline.", steps_used=attempt)
        retries = run["retries"] + int(run["status"] == "Blocked")
        if retryable and attempt >= run["step_limit"]:
            return finish(tx, who, run, "Budget exceeded", detail, steps_used=attempt, retries=retries)
        if retryable and retries < RETRY_LIMIT:
            update(tx, who, RUNS, run["id"], status="Blocked", steps_used=attempt, retries=retries)
            crm.activity(tx, who, "Orchestration run blocked", detail)
            return {"status": "Blocked"}
        return finish(tx, who, run, "Failed", detail, steps_used=attempt, retries=retries)
    tx.execute("RELEASE SAVEPOINT runtime_step")
    trace(tx, who, run["id"], step, agent, "Passed", "Verified" if result is not None else "Source and dependency checks passed")
    retries = run["retries"] + int(run["status"] == "Blocked")
    if result is not None:
        return finish(tx, who, run, "Completed", "The workflow outcome was verified.", result,
                      cursor=run["cursor"] + 1, steps_used=attempt, retries=retries)
    if attempt >= run["step_limit"]:
        return finish(tx, who, run, "Budget exceeded", "No budget remains for execution.", steps_used=attempt, retries=retries)
    status = "Awaiting approval" if requires_review else "Ready"
    update(tx, who, RUNS, run["id"], status=status, cursor=1, steps_used=attempt, retries=retries)
    if requires_review:
        reviewers = tx.all("""SELECT user_id FROM memberships WHERE organization_id = ? AND active = 1
                              AND role IN ('owner', 'admin') AND user_id <> ?""", (who.organization_id, who.user_id))
        if not reviewers:
            return finish(tx, who, run, "Failed", "Add an active independent owner or admin to approve this workflow.")
        for person in reviewers:
            notice(tx, who, person["user_id"], "Orchestration approval requested", WORKFLOWS[run["workflow"]]["label"],
                   "runtime?run=" + run["id"])
        trace(tx, who, run["id"], "Request approval", "Runtime", status, "An independent owner or admin must review the run.")
        crm.activity(tx, who, "Orchestration approval requested", WORKFLOWS[run["workflow"]]["label"])
    return {"status": status}


def mount(api, Auth):
    tags = ["Agent Orchestration"]

    @api.get(ROOT, tags=tags)
    def overview(auth: Auth, offset: Slice = 0):
        tx, who = auth
        predicate, args = scope(who)
        page = crm.page(tx, "id, workflow, status, paused, created_at, deadline, steps_used, retries", f"FROM {RUNS}",
                        f"organization_id = ? AND {predicate}", (who.organization_id, *args), "created_at DESC, id", 25, offset)
        totals = tx.all(f"""SELECT status, COUNT(*) AS n, SUM(retries) AS retries, SUM(steps_used) AS attempts FROM {RUNS}
                           WHERE organization_id = ? AND {predicate} GROUP BY status""", (who.organization_id, *args))
        completed = next((row for row in totals if row["status"] == "Completed"), None)
        closed = sum(row["n"] for row in totals if row["status"] in TERMINAL)
        attempts = sum(row["attempts"] for row in totals)
        successful = completed["n"] if completed else 0
        recent = tx.all(f"""SELECT created_at, finished_at FROM {RUNS} WHERE organization_id = ? AND {predicate}
                          AND status = 'Completed' ORDER BY finished_at DESC LIMIT 50""", (who.organization_id, *args))
        latency = command.avg((datetime.fromisoformat(row["finished_at"]) - datetime.fromisoformat(row["created_at"])).total_seconds()
                              for row in recent)
        catalogue = {key: item for key, item in WORKFLOWS.items()
                     if key != "initiative_activation" or who.role in strategy.LEADERS}
        denials = tx.scalar(f"""SELECT COUNT(*) FROM {EVENTS} e JOIN {RUNS} r
                               ON e.organization_id = r.organization_id AND e.run_id = r.id
                               WHERE e.organization_id = ? AND e.outcome = 'Policy denied' AND {predicate}""",
                            (who.organization_id, *args))
        return {"enabled": policy_enabled(tx, who), "catalogue": catalogue, "runs": page, "metrics": {
            "policy_denials": denials,
            "completion_percent": round(100 * successful / closed, 1) if closed else None,
            "retry_percent": round(100 * sum(row["retries"] for row in totals) / attempts, 1) if attempts else None,
            "steps_per_completed_run": round(completed["attempts"] / successful, 2) if successful else None,
            "average_recent_completion_seconds": latency,
        }}

    @api.put(ROOT + "/policy", tags=tags)
    def set_policy(form: Policy, auth: Auth):
        tx, who = auth
        crm.require(who.role in ADMIN)
        tx.execute(f"""INSERT INTO {POLICY} (id, organization_id, enabled, updated_at) VALUES (?, ?, ?, ?)
                       ON CONFLICT (organization_id) DO UPDATE SET enabled = excluded.enabled, updated_at = excluded.updated_at""",
                   (crm.record_id(), who.organization_id, int(form.enabled), timestamp()))
        crm.activity(tx, who, "Orchestration runtime " + ("enabled" if form.enabled else "paused"), "Workspace kill switch")
        return {"enabled": form.enabled}

    @api.post(ROOT + "/runs", tags=tags, status_code=201)
    def create(form: Request, auth: Auth):
        tx, who = auth
        command.check_manager(who)
        key = str(form.request_id)
        workflow = classify(form.request)
        subject = None
        if workflow == "initiative_activation" and form.initiative_id and not form.action_id:
            strategy.authorise(who)
            subject = str(form.initiative_id)
        elif workflow == "management_reminder" and form.action_id and not form.initiative_id:
            subject = str(form.action_id)
        elif workflow != "kpi_snapshot" or form.action_id or form.initiative_id:
            raise HTTPException(422, "Select the matching record for this workflow.")
        existing = tx.one(f"SELECT * FROM {RUNS} WHERE organization_id = ? AND id = ?", (who.organization_id, key))
        if existing:
            if (existing["requester_id"], existing["workflow"], existing["request"], existing["subject_id"], existing["step_limit"]) != (
                who.user_id, workflow, form.request, subject, form.step_limit
            ) or datetime.fromisoformat(existing["deadline"]) - datetime.fromisoformat(existing["created_at"]) != timedelta(minutes=form.timeout_minutes):
                raise HTTPException(409, "This request ID was already used.")
            return {"id": key}
        if not policy_enabled(tx, who):
            raise HTTPException(409, "Runtime is paused by the workspace kill switch.")
        if workflow == "initiative_activation":
            strategy.check_initiative(tx, who, subject)
        elif workflow == "management_reminder":
            command.check_reminder(tx, who, subject)
        now = datetime.now(timezone.utc)
        tx.execute(f"""INSERT INTO {RUNS} (id,organization_id,requester_id,requester_role,workflow,request,subject_id,
                       status,cursor,steps_used,retries,step_limit,deadline,created_at) VALUES (?,?,?,?,?,?,?,'Ready',0,0,0,?,?,?)""",
                   (key, who.organization_id, who.user_id, who.role, workflow, form.request, subject, form.step_limit,
                    timestamp(now + timedelta(minutes=form.timeout_minutes)), timestamp(now)))
        trace(tx, who, key, "Classify and plan", "Runtime", "Ready", WORKFLOWS[workflow]["label"])
        crm.activity(tx, who, "Orchestration run created", WORKFLOWS[workflow]["label"])
        return {"id": key}

    @api.get(ROOT + "/runs/{key}", tags=tags)
    def detail(key: UUID, auth: Auth):
        tx, who = auth
        run = visible(tx, who, key)
        if run["result"]:
            run["result"] = json.loads(run["result"])
        if run["workflow"] == "kpi_snapshot" and run["requester_id"] == who.user_id and who.role != run["requester_role"] and who.role not in ADMIN:
            crm.require(False, "The run was created under a different workspace role.")
        run["plan"] = WORKFLOWS[run["workflow"]]["steps"]
        run["label"] = WORKFLOWS[run["workflow"]]["label"]
        run["expired"] = run["status"] not in TERMINAL and timestamp() >= run["deadline"]
        run["enabled"] = policy_enabled(tx, who)
        run["trace"] = tx.all(f"SELECT * FROM {EVENTS} WHERE organization_id = ? AND run_id = ? ORDER BY sequence",
                              (who.organization_id, str(key)))
        return run

    @api.post(ROOT + "/runs/{key}/advance", tags=tags)
    def advance_run(key: UUID, form: Advance, auth: Auth):
        tx, who = auth
        run = visible(tx, who, key)
        if run["steps_used"] != form.expected_steps:
            raise HTTPException(409, "This run has changed. Refresh before advancing.")
        return advance(tx, who, run)

    @api.post(ROOT + "/runs/{key}/review", tags=tags)
    def review(key: UUID, form: Review, auth: Auth):
        tx, who = auth
        crm.require(who.role in ADMIN)
        run = visible(tx, who, key)
        crm.require(run["requester_id"] != who.user_id, "An independent owner or admin must review this run.")
        if run["status"] != "Awaiting approval":
            raise HTTPException(409, "This run does not have a pending approval.")
        if terminal := expire_or_budget(tx, who, run):
            return terminal
        decision = {"approver_id": who.user_id, "decision": form.reason}
        notice(tx, who, run["requester_id"], "Orchestration run " + ("approved" if form.decision == "Approve" else "rejected"),
               WORKFLOWS[run["workflow"]]["label"], "runtime?run=" + str(key))
        if form.decision == "Reject":
            return finish(tx, who, run, "Rejected", form.reason, **decision)
        update(tx, who, RUNS, key, status="Ready", **decision)
        trace(tx, who, str(key), "Review proposal", "Runtime", "Approved", form.reason)
        crm.activity(tx, who, "Orchestration run approved", WORKFLOWS[run["workflow"]]["label"])
        return {"status": "Ready"}

    @api.put(ROOT + "/runs/{key}/pause", tags=tags)
    def pause(key: UUID, form: RuntimePause, auth: Auth):
        tx, who = auth
        run = visible(tx, who, key)
        if run["status"] in TERMINAL:
            raise HTTPException(409, "This run is already closed.")
        if terminal := expire_or_budget(tx, who, run):
            return terminal
        if bool(run["paused"]) != form.paused:
            label = "Paused" if form.paused else "Resumed"
            update(tx, who, RUNS, key, paused=int(form.paused))
            trace(tx, who, str(key), "Operator control", "Runtime", label, "Updated by a workspace operator.")
            crm.activity(tx, who, "Orchestration run " + label.lower(), WORKFLOWS[run["workflow"]]["label"])
        return {"paused": form.paused}

    @api.post(ROOT + "/runs/{key}/stop", tags=tags)
    def stop(key: UUID, auth: Auth):
        tx, who = auth
        run = visible(tx, who, key)
        if run["status"] in TERMINAL:
            raise HTTPException(409, "This run is already closed.")
        if terminal := expire_or_budget(tx, who, run):
            return terminal
        return finish(tx, who, run, "Stopped", "Stopped by a workspace operator.")
