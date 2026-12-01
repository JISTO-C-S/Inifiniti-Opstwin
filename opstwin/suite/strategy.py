"""Workspace strategy evidence, decisions, OKRs and initiative outcomes."""
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import Field, HttpUrl, StringConstraints, model_validator

from .. import crm, platform
from ..models import Form, Name, amount_minor, timestamp
from .shared import ADMIN, Money, Slice, add, get, local_today, notice, rows, update

ROOT = "/suite/strategy"
LEADERS = ADMIN | {"sales_manager", "department_manager", "project_manager", "finance_user"}
OBJECTIVES = "strategy_objectives"
EVIDENCE = "strategy_evidence"
RESULTS = "strategy_results"
SCENARIOS = "strategy_scenarios"
INITIATIVES = "strategy_initiatives"
Narrative = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Reading = Annotated[Decimal, Field(max_digits=13, decimal_places=4)]


class Objective(Form):
    title: Name
    rationale: Narrative
    parent_id: UUID | None = None
    owner_id: UUID
    due_on: date


class StrategyEvidence(Form):
    category: Literal["Strength", "Weakness", "Opportunity", "Threat", "Political", "Economic",
                      "Social", "Technological", "Legal", "Environmental", "Competitor", "Internal"]
    subject: Name
    finding: Narrative
    reference: HttpUrl | None = None
    source: Name
    quality: Literal["Verified", "Preliminary", "Assumption"]
    observed_on: date


class Scenario(Form):
    title: Name
    assumptions: Narrative
    investment: Money
    expected_benefit: Money
    people_days: Annotated[int, Field(ge=0, le=1_000_000)]


class StrategyDecision(Form):
    decision: Literal["Approve", "Reject"]
    reason: Narrative
    scenario_id: UUID | None = None


class KeyResult(Form):
    title: Name
    unit: Name
    baseline: Reading
    target: Reading

    @model_validator(mode="after")
    def different_target(self):
        if self.baseline == self.target:
            raise ValueError("The baseline and target must differ.")
        return self


class Observation(Form):
    actual: Reading
    source: Name
    observed_on: date


class Initiative(Form):
    title: Name
    owner_id: UUID
    due_on: date


class Outcome(Form):
    outcome: Narrative
    actual_cost: Money | None = None
    actual_benefit: Money | None = None
    source: Name | None = None

    @model_validator(mode="after")
    def financial_evidence(self):
        fields = (self.actual_cost, self.actual_benefit, self.source)
        if any(value is not None for value in fields) and any(value is None for value in fields):
            raise ValueError("Enter cost, benefit and a source together.")
        return self


def authorise(who):
    crm.require(who.role in LEADERS)


def leader(tx, who, key):
    return crm.member_for(tx, who, key, LEADERS)


def validate_due(tx, who, due_on):
    if due_on < local_today(tx, who):
        raise HTTPException(422, "Choose a due date today or later.")


def validate_observation(tx, who, observed_on):
    if observed_on > local_today(tx, who):
        raise HTTPException(422, "Choose an observation date today or earlier.")


def roi(cost, benefit):
    if cost in (None, 0) or benefit is None:
        return None
    return round(100 * (Decimal(benefit) - cost) / cost, 2)


def check_initiative(tx, who, key):
    entry = get(tx, who, INITIATIVES, key, "Initiative")
    objective = get(tx, who, OBJECTIVES, entry["objective_id"], "Objective")
    if objective["status"] != "Approved" or entry["status"] != "Proposed":
        raise HTTPException(409, "Activation requires a proposed initiative under an approved objective.")
    if entry["due_on"] < local_today(tx, who).isoformat():
        raise HTTPException(409, "The initiative due date has passed.")
    leader(tx, who, entry["owner_id"])
    return entry


def activate(tx, who, key, run_id):
    entry = check_initiative(tx, who, key)
    update(tx, who, INITIATIVES, key, status="Active", execution_run=run_id)
    notice(tx, who, entry["owner_id"], "Strategic initiative assigned", entry["title"],
           "strategy?objective=" + entry["objective_id"])
    crm.activity(tx, who, "Strategic initiative activated", entry["title"])
    saved = get(tx, who, INITIATIVES, key, "Initiative")
    if saved["status"] != "Active" or saved["execution_run"] != run_id:
        raise RuntimeError("Initiative verification failed")
    return {"initiative_id": key, "objective_id": entry["objective_id"], "status": "Active"}


def result_view(row, today, due_on):
    row["progress_percent"] = None
    row["drift"] = "Unmeasured"
    if row["actual"] is not None:
        baseline, target, actual = (Decimal(row[key]) for key in ("baseline", "target", "actual"))
        progress = round(100 * (actual - baseline) / (target - baseline), 1)
        row["progress_percent"] = progress
        row["drift"] = ("Target met" if progress >= 100 else "Past due" if today > due_on else
                        "Moving away" if progress < 0 else "In progress")
    return row


def initiative_view(row, today):
    row["overdue"] = row["status"] == "Active" and row["due_on"] < today
    row["roi_percent"] = roi(row["actual_cost"], row["actual_benefit"])
    row["benefit_variance"] = row["actual_benefit"] - row["expected_benefit"] if (
        row["actual_benefit"] is not None and row["expected_benefit"] is not None) else None
    return row


def mount(api, Auth):
    tags = ["Business Strategy"]

    @api.get(ROOT + "/objectives", tags=tags)
    def objectives(auth: Auth, offset: Slice = 0):
        tx, who = auth
        authorise(who)
        return crm.page(tx, "o.*, u.name AS owner", f"FROM {OBJECTIVES} o JOIN users u ON u.id = o.owner_id",
                        "o.organization_id = ?", (who.organization_id,), "o.created_at DESC, o.id", 25, offset)

    @api.post(ROOT + "/objectives", tags=tags, status_code=201)
    def create_objective(form: Objective, auth: Auth):
        tx, who = auth
        authorise(who)
        leader(tx, who, form.owner_id)
        validate_due(tx, who, form.due_on)
        if form.parent_id:
            parent = get(tx, who, OBJECTIVES, form.parent_id, "Parent objective")
            if parent["status"] != "Approved" or form.due_on.isoformat() > parent["due_on"]:
                raise HTTPException(422, "Use an approved parent with a due date on or after this objective.")
        key = add(tx, who, OBJECTIVES, title=form.title, rationale=form.rationale.strip(), owner_id=str(form.owner_id),
                  due_on=form.due_on.isoformat(), created_by=who.user_id, status="Draft", created_at=timestamp(),
                  parent_id=str(form.parent_id) if form.parent_id else None)
        crm.activity(tx, who, "Strategic objective drafted", form.title)
        return {"id": key}

    @api.get(ROOT + "/objectives/{key}", tags=tags)
    def objective_detail(key: UUID, auth: Auth):
        tx, who = auth
        authorise(who)
        objective = get(tx, who, OBJECTIVES, key, "Objective")
        today = local_today(tx, who).isoformat()
        scenarios = tx.all(f"SELECT * FROM {SCENARIOS} WHERE organization_id = ? AND objective_id = ? ORDER BY created_at, id",
                           (who.organization_id, str(key)))
        for item in scenarios:
            item["net_benefit"] = item["expected_benefit"] - item["investment"]
            item["expected_roi_percent"] = roi(item["investment"], item["expected_benefit"])
        initiatives = tx.all(f"""SELECT i.*, u.name AS owner
                                FROM {INITIATIVES} i JOIN users u ON u.id = i.owner_id
                                WHERE i.organization_id = ? AND i.objective_id = ? ORDER BY i.due_on, i.id""",
                             (who.organization_id, str(key)))
        selected = next((row for row in scenarios if row["id"] == objective["selected_scenario_id"]), None)
        financially_closed = initiatives and all(row["status"] == "Completed" and row["actual_benefit"] is not None
                                                 for row in initiatives)
        variance = None
        if selected and financially_closed:
            variance = sum(row["actual_benefit"] for row in initiatives) - selected["expected_benefit"]
        for row in initiatives:
            row["expected_benefit"] = selected["expected_benefit"] if selected and len(initiatives) == 1 else None
        key_results = tx.all(f"SELECT * FROM {RESULTS} WHERE organization_id = ? AND objective_id = ? ORDER BY title, id",
                             (who.organization_id, str(key)))
        evidence = tx.all(f"""SELECT * FROM {EVIDENCE} WHERE organization_id = ? AND objective_id = ?
                              ORDER BY observed_on DESC, created_at DESC, id""", (who.organization_id, str(key)))
        observed = [result_view(row, today, objective["due_on"]) for row in key_results]
        measured = [row["progress_percent"] for row in observed if row["progress_percent"] is not None]
        converted = sum(row["status"] in {"Active", "Completed"} for row in initiatives)
        objective["evidence"] = evidence
        objective["scenarios"] = scenarios
        objective["results"] = observed
        objective["initiatives"] = [initiative_view(row, today) for row in initiatives]
        objective["children"] = rows(tx, who, OBJECTIVES, columns="id, title, status, due_on",
                                    where="parent_id = ?", params=(str(key),), order="due_on, id", limit=25)["items"]
        objective["review_priorities"] = [
            {"title": row["title"], "action": "Review the deadline and reallocate capacity if the initiative still supports the objective."}
            for row in objective["initiatives"] if row["overdue"]
        ] + [
            {"title": row["title"], "action": "Check the measurement and revise the initiative priority or milestone."}
            for row in observed if row["drift"] in {"Past due", "Moving away"}
        ]
        objective["metrics"] = {
            "benefit_forecast_variance": variance,
            "forecast_currency": selected["currency"] if selected else None,
            "activation_percent": round(100 * converted / len(initiatives), 1) if initiatives else None,
            "measured_results": len(measured),
            "average_okr_progress": round(sum(measured) / len(measured), 1) if measured else None,
            "overdue_initiatives": sum(row["overdue"] for row in initiatives),
        }
        return objective

    def add_child(tx, who, key, table, **values):
        # Cap detail collections so a portfolio remains a bounded workspace read.
        total = tx.scalar(f"SELECT COUNT(*) FROM {table} WHERE organization_id = ? AND objective_id = ?",
                          (who.organization_id, str(key)))
        if total >= 100:
            raise HTTPException(409, "This objective already has 100 records of this type.")
        return add(tx, who, table, objective_id=str(key), **values)

    @api.post(ROOT + "/objectives/{key}/evidence", tags=tags, status_code=201)
    def add_evidence(key: UUID, form: StrategyEvidence, auth: Auth):
        tx, who = auth
        authorise(who)
        get(tx, who, OBJECTIVES, key, "Objective")
        validate_observation(tx, who, form.observed_on)
        row = add_child(tx, who, key, EVIDENCE, category=form.category, subject=form.subject, finding=form.finding,
                        source=form.source, reference=str(form.reference) if form.reference else None, quality=form.quality,
                        observed_on=form.observed_on.isoformat(), recorded_by=who.user_id, created_at=timestamp())
        crm.activity(tx, who, "Strategy evidence recorded", form.subject)
        return {"id": row}

    @api.post(ROOT + "/objectives/{key}/scenarios", tags=tags, status_code=201)
    def add_scenario(key: UUID, form: Scenario, auth: Auth):
        tx, who = auth
        authorise(who)
        objective = get(tx, who, OBJECTIVES, key, "Objective")
        if objective["status"] != "Draft":
            raise HTTPException(409, "Add scenario options before the leadership decision.")
        currency = platform.organization(tx, who)["currency"]
        row = add_child(tx, who, key, SCENARIOS, title=form.title, assumptions=form.assumptions, investment=amount_minor(form.investment),
                        expected_benefit=amount_minor(form.expected_benefit), currency=currency, people_days=form.people_days,
                        created_at=timestamp())
        crm.activity(tx, who, "Strategy scenario modelled", form.title)
        return {"id": row}

    @api.post(ROOT + "/objectives/{key}/decision", tags=tags)
    def decide(key: UUID, form: StrategyDecision, auth: Auth):
        tx, who = auth
        crm.require(who.role in ADMIN)
        item = get(tx, who, OBJECTIVES, key, "Objective")
        if item["status"] != "Draft":
            raise HTTPException(409, "This objective already has a decision.")
        approved = form.decision == "Approve"
        if form.scenario_id:
            scenario = get(tx, who, SCENARIOS, form.scenario_id, "Scenario")
            if scenario["objective_id"] != str(key) or not approved:
                raise HTTPException(422, "Choose a scenario from this objective when approving it.")
        if approved:
            if not form.scenario_id and tx.one(
                f"SELECT id FROM {SCENARIOS} WHERE organization_id = ? AND objective_id = ? LIMIT 1",
                (who.organization_id, str(key)),
            ):
                raise HTTPException(422, "Select the scenario approved for execution.")
            validate_due(tx, who, date.fromisoformat(item["due_on"]))
            leader(tx, who, item["owner_id"])
            if not tx.one(f"SELECT id FROM {EVIDENCE} WHERE organization_id = ? AND objective_id = ? LIMIT 1",
                          (who.organization_id, str(key))):
                raise HTTPException(409, "Record source-backed evidence before approving the objective.")
        status = "Approved" if approved else "Rejected"
        update(tx, who, OBJECTIVES, key, status=status, decision=form.reason, decided_by=who.user_id,
               selected_scenario_id=str(form.scenario_id) if form.scenario_id else None)
        notice(tx, who, item["owner_id"], "Strategic objective " + status.lower(), item["title"], "strategy?objective=" + str(key))
        crm.activity(tx, who, "Strategic objective " + status.lower(), item["title"])
        return {"status": status}

    @api.post(ROOT + "/objectives/{key}/results", tags=tags, status_code=201)
    def add_result(key: UUID, form: KeyResult, auth: Auth):
        tx, who = auth
        authorise(who)
        item = get(tx, who, OBJECTIVES, key, "Objective")
        if item["status"] == "Rejected":
            raise HTTPException(409, "This objective was rejected.")
        row = add_child(tx, who, key, RESULTS, title=form.title, unit=form.unit, baseline=str(form.baseline),
                        target=str(form.target))
        crm.activity(tx, who, "Strategic key result defined", form.title)
        return {"id": row}

    @api.post(ROOT + "/results/{key}/observation", tags=tags)
    def observe(key: UUID, form: Observation, auth: Auth):
        tx, who = auth
        authorise(who)
        row = get(tx, who, RESULTS, key, "Key result")
        item = get(tx, who, OBJECTIVES, row["objective_id"], "Objective")
        crm.require(who.role in ADMIN or item["owner_id"] == who.user_id)
        validate_observation(tx, who, form.observed_on)
        if item["status"] != "Approved" or (row["observed_on"] and form.observed_on.isoformat() < row["observed_on"]):
            raise HTTPException(409, "Use an approved objective and an observation at least as recent as the existing observation.")
        update(tx, who, RESULTS, key, actual=str(form.actual), source=form.source, observed_on=form.observed_on.isoformat())
        crm.activity(tx, who, "Strategic key result measured", row["title"])
        return {"id": str(key)}

    @api.post(ROOT + "/objectives/{key}/initiatives", tags=tags, status_code=201)
    def propose_initiative(key: UUID, form: Initiative, auth: Auth):
        tx, who = auth
        authorise(who)
        item = get(tx, who, OBJECTIVES, key, "Objective")
        validate_due(tx, who, form.due_on)
        if item["status"] != "Approved" or form.due_on.isoformat() > item["due_on"]:
            raise HTTPException(409, "Initiatives need an approved objective and a due date within the objective.")
        leader(tx, who, form.owner_id)
        scenario_id = item["selected_scenario_id"]
        currency = get(tx, who, SCENARIOS, scenario_id, "Scenario")["currency"] if scenario_id else platform.organization(tx, who)["currency"]
        row = add_child(tx, who, key, INITIATIVES, scenario_id=scenario_id, title=form.title, owner_id=str(form.owner_id),
                        currency=currency, due_on=form.due_on.isoformat(), status="Proposed", created_at=timestamp())
        crm.activity(tx, who, "Strategic initiative proposed", form.title)
        return {"id": row}

    @api.post(ROOT + "/initiatives/{key}/outcome", tags=tags)
    def finish(key: UUID, form: Outcome, auth: Auth):
        tx, who = auth
        authorise(who)
        entry = get(tx, who, INITIATIVES, key, "Initiative")
        crm.require(who.role in ADMIN or entry["owner_id"] == who.user_id)
        if entry["status"] != "Active":
            raise HTTPException(409, "Only active initiatives can be completed.")
        update(tx, who, INITIATIVES, key, status="Completed", outcome=form.outcome, finished_at=timestamp(),
               actual_cost=amount_minor(form.actual_cost) if form.actual_cost is not None else None,
               actual_benefit=amount_minor(form.actual_benefit) if form.actual_benefit is not None else None,
               actual_source=form.source)
        crm.activity(tx, who, "Strategic initiative completed", entry["title"])
        return {"status": "Completed"}
