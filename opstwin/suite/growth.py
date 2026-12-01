"""Evidence, approvals and CRM handoffs for the revenue workspace."""
import json
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import AwareDatetime, Field, TypeAdapter, ValidationError

from .. import crm, platform
from ..models import CustomerInput, FollowupInput, Form, LeadInput, LeadUpdate, Name, ProjectInput, Short, amount_minor, normalize_email, timestamp
from ..security import SALES_ROLES
from . import growth_connector, prospects
from .growth_catalogue import AGENTS, FIELD_TYPES
from .shared import ADMIN, Slice, add, local_today, notice, rows, update
from .workflow import convert_project

ROOT = "/suite/growth"
RECORDS = "growth_records"
EVENTS = "growth_events"
Kind = Literal["accounts", "campaigns", "deals", "partners"]
COUNT = TypeAdapter(Annotated[int, Field(ge=0, le=1_000_000_000)])
SCORE = TypeAdapter(Annotated[int, Field(ge=0, le=100)])
Date = TypeAdapter(date)
MANAGERS = ADMIN | {"sales_manager"}
REVIEW_ROLES = {
    "Brand approval": MANAGERS,
    "Legal approval": ADMIN,
    "Finance approval": ADMIN | {"finance_user"},
}
REVIEWS = {
    "campaigns": ("Brand approval", "Legal approval"),
    "deals": ("Finance approval",),
    "partners": ("Legal approval", "Finance approval"),
}
APPROVAL_STAGE = {"campaigns": "Review", "deals": "Commercial design", "partners": "Due diligence"}
TERMINAL = {"Reviewed", "Completed", "Won", "Lost", "Offboarded"}


class RecordForm(Form):
    title: Name
    owner_id: UUID | None = None
    customer_id: UUID | None = None
    lead_id: UUID | None = None
    details: dict[str, str | int | None]


class EditRecord(Form):
    revision: int = Field(ge=1)
    details: dict[str, str | int | None]


class LogGrowthEvent(Form):
    action: Name
    source: Name
    observed_on: date
    revision: int = Field(ge=1)
    details: dict[str, str | int | None] = Field(default_factory=dict)


class Transition(Form):
    target: Name
    reason: Name
    revision: int = Field(ge=1)


class Enquiry(Form):
    request_id: UUID
    company: Name
    recipient: str
    permission_reference: Name
    permission_date: date
    question: Short = ""
    owner_id: UUID
    followup_at: AwareDatetime


class SuppressContact(Form):
    recipient: str
    reason: Name


class PartnerReferral(Form):
    lead_id: UUID
    source: Name
    observed_on: date


def fail(message, code=422):
    raise HTTPException(code, message)


def can_read(who, kind):
    return who.can("crm.write") or (who.role == "finance_user" and kind in {"deals", "partners"})


def scope(who, kind):
    crm.require(can_read(who, kind))
    if who.role in MANAGERS or who.role == "finance_user":
        return "1 = 1", ()
    return "owner_id = ?", (who.user_id,)


def record(tx, who, kind, key):
    predicate, args = scope(who, kind)
    return crm.found(tx.one(f"""SELECT * FROM {RECORDS} WHERE organization_id = ? AND kind = ? AND id = ?
                             AND {predicate}""", (who.organization_id, kind, str(key), *args)), "Growth record")


def edit_allowed(who, item):
    return who.can("crm.write") and (who.role in MANAGERS or item["owner_id"] == who.user_id)


def decode(raw):
    return json.loads(raw)


def clean(specs, payload):
    if set(payload) - {spec.key for spec in specs}:
        fail("One or more fields are not valid for this action.")
    result = {}
    for spec in specs:
        value = payload.get(spec.key)
        if value in (None, ""):
            if spec.required:
                fail(f"{spec.label} is required.")
            continue
        try:
            if spec.type in FIELD_TYPES:
                parsed = FIELD_TYPES[spec.type].validate_python(value)
                if isinstance(parsed, str) and not parsed.strip():
                    raise ValueError()
                result[spec.key] = amount_minor(parsed) if spec.type == "money" else parsed
            elif spec.type == "date":
                result[spec.key] = Date.validate_python(value).isoformat()
            elif spec.type in {"count", "score"}:
                result[spec.key] = (COUNT if spec.type == "count" else SCORE).validate_python(value)
            elif spec.type == "email":
                result[spec.key] = normalize_email(value)
            elif value in spec.options:
                result[spec.key] = value
            else:
                raise ValueError()
        except (ValueError, TypeError, AttributeError, ValidationError):
            fail(f"Enter a valid value for {spec.label}.")
    return result


def epoch(item, revision):
    if item["revision"] != revision:
        fail("The record changed. Refresh and try again.", 409)


def emit(tx, who, item, action, details):
    key = add(tx, who, EVENTS, record_id=item["id"], action=action, actor_id=who.user_id,
              lead_id=details.get("lead_id"), revision=item["revision"], details=json.dumps(details), created_at=timestamp())
    update(tx, who, RECORDS, item["id"], updated_at=timestamp())
    crm.activity(tx, who, "Growth · " + action, item["title"], item["customer_id"], item["lead_id"])
    return key


def event_rows(tx, who, item, action):
    return tx.all(f"""SELECT * FROM {EVENTS} WHERE organization_id = ? AND record_id = ?
                       AND action = ? ORDER BY created_at DESC, id DESC""",
                  (who.organization_id, item["id"], action))


def approvals(tx, who, item):
    reviews = {}
    for action in REVIEWS.get(item["kind"], ()):
        for entry in event_rows(tx, who, item, action):
            if entry["revision"] != item["revision"] or entry["actor_id"] == item["created_by"]:
                continue
            reviewer = tx.one("""SELECT role FROM memberships WHERE organization_id = ?
                                  AND user_id = ? AND active = 1""", (who.organization_id, entry["actor_id"]))
            if reviewer and reviewer["role"] in REVIEW_ROLES[action] and entry["actor_id"] not in reviews.values():
                reviews[action] = entry["actor_id"]
                break
    return reviews


def ensure_approvals(tx, who, item):
    if set(approvals(tx, who, item)) != set(REVIEWS.get(item["kind"], ())):
        fail("Independent reviewers must approve this revision before it can advance.", 409)


def next_stages(item):
    kind, state = item["kind"], item["stage"]
    stages = AGENTS[kind]["stages"]
    if kind == "deals":
        if state in TERMINAL:
            return []
        if state == "Negotiation":
            return ["Won", "Lost"]
        return [stages[stages.index(state) + 1], "Lost"]
    if kind == "partners" and state in {"Active", "Review"}:
        return ["Review", "Offboarded"] if state == "Active" else ["Active", "Offboarded"]
    if kind == "accounts" and state == "Reviewed":
        return ["Planned"]
    index = stages.index(state) + 1
    return list(stages[index:index + 1])


def lead_totals(tx, who, item, action=None):
    predicate, args = crm.lead_scope(who, "l")
    if action:
        link = (f"EXISTS (SELECT 1 FROM {EVENTS} e WHERE e.organization_id = l.organization_id "
                "AND e.lead_id = l.id AND e.record_id = ? AND e.action = ?)")
        values = (item["id"], action)
    else:
        link = "l.customer_id = ?"
        values = (item["customer_id"],)
    currency = item["currency"]
    result = tx.one(f"""SELECT COUNT(*) AS total, COUNT(CASE WHEN stage = 'Won' THEN 1 END) AS won,
                    COALESCE(SUM(CASE WHEN stage IN ('New','Contacted') AND currency = ? THEN amount_minor END), 0) AS pipeline_minor,
                    COALESCE(SUM(CASE WHEN stage = 'Won' AND currency = ? THEN amount_minor END), 0) AS won_value_minor
                    FROM leads l WHERE organization_id = ? AND archived_at IS NULL AND {link} AND {predicate}""",
                    (currency, currency, who.organization_id, *values, *args))
    return {key: int(value) for key, value in result.items()}


def percent(n, d):
    return round(n * 100 / d, 1) if d else None


def metrics(tx, who, item):
    kind = item["kind"]
    if kind == "accounts":
        stakeholders = [decode(event["details"]) for event in event_rows(tx, who, item, "Stakeholder")]
        role_keys = {(value["unit"].casefold(), value["role"].casefold()) for value in stakeholders}
        verified = {(value["unit"].casefold(), value["role"].casefold()) for value in stakeholders
                    if value["certainty"] == "Verified contact"}
        meetings = sum(decode(event["details"])["outcome"] == "Meeting" for event in event_rows(tx, who, item, "Engagement"))
        totals = lead_totals(tx, who, item)
        return {**totals, "engagements": len(event_rows(tx, who, item, "Engagement")), "meetings": meetings,
                "buying_group_coverage_percent": percent(len(verified), len(role_keys)),
                "conversion_percent": percent(totals["won"], totals["total"])}
    if kind == "campaigns":
        periods = [decode(event["details"]) for event in event_rows(tx, who, item, "Performance")]
        totals = {field: sum(value[field] for value in periods) for field in ("traffic", "enquiries", "spend", "sent", "opt_out")}
        routed = tx.scalar(f"SELECT COUNT(*) FROM {EVENTS} WHERE organization_id = ? AND record_id = ? AND action = 'Enquiry routed'",
                           (who.organization_id, item["id"]))
        return {**totals, **lead_totals(tx, who, item, "Enquiry routed"), "routed": routed,
                "conversion_percent": percent(totals["enquiries"], totals["traffic"]),
                "cost_per_lead_minor": round(totals["spend"] / routed) if routed else None,
                "opt_out_percent": percent(totals["opt_out"], totals["sent"])}
    if kind == "partners":
        active = event_rows(tx, who, item, "Stage · Active")
        revenue = [decode(event["details"])["amount"] for event in event_rows(tx, who, item, "Sourced revenue")]
        return {**lead_totals(tx, who, item, "Referral"),
                "sourced_revenue_minor": sum(revenue) if revenue else None,
                "activation_days": (datetime.fromisoformat(active[-1]["created_at"]) -
                    datetime.fromisoformat(item["created_at"])).days if active else None,
                "incidents": len(event_rows(tx, who, item, "Compliance incident"))}
    plan = decode(item["details"])
    latest = event_rows(tx, who, item, "Close actual")
    actual = decode(latest[0]["details"]) if latest else {}
    closed = event_rows(tx, who, item, "Stage · " + item["stage"]) if item["stage"] in TERMINAL else []
    cost, value, forecast = actual.get("cost"), actual.get("value"), plan.get("forecast")
    close_date = plan.get("close")
    date_variance = (datetime.fromisoformat(closed[0]["created_at"]).date() -
                     date.fromisoformat(close_date)).days if closed and close_date else None
    return {"qualification_percent": percent(sum(bool(plan.get(key)) for key in ("need", "budget", "authority", "timing", "fit")), 5),
            "sales_cycle_days": (datetime.fromisoformat(closed[0]["created_at"]) -
                                 datetime.fromisoformat(item["created_at"])).days if closed else None,
            "forecast_date_variance_days": date_variance,
            "forecast_error_percent": percent(abs(value - forecast), value) if value and forecast is not None else None,
            "margin_percent": percent(value - cost, value) if value and cost is not None else None,
            "handoff_complete": bool(plan.get("handoff")) and item["stage"] == "Won"}


def change_deal(tx, who, item, form, plan):
    lead = crm.lead(tx, who, item["lead_id"])
    if lead["currency"] != item["currency"]:
        fail("The CRM currency no longer matches this deal.", 409)
    if form.target in {"Won", "Lost"}:
        if lead["stage"] in {"Won", "Lost"} and lead["stage"] != form.target:
            fail("The CRM opportunity was already closed with a different outcome.", 409)
        if not plan.get("handoff"):
            fail("Record the delivery handoff or loss analysis before closing.")
        stage = form.target
        amount = Decimal(lead["amount_minor"]) / 100
        if stage == "Won":
            ensure_approvals(tx, who, item)
            latest = event_rows(tx, who, item, "Close actual")
            if not latest or latest[0]["revision"] != item["revision"]:
                fail("Record the confirmed close value and source before winning.")
            actual = decode(latest[0]["details"])
            if actual["value"] != plan.get("price"):
                fail("Reconcile the confirmed value with the pricing revision and request approval again.", 409)
            amount = Decimal(actual["value"]) / 100
        crm.update_lead(tx, who, lead["id"], LeadUpdate(title=lead["title"], stage=stage, notes=lead["notes"],
                                                        source=lead["source"], amount=amount))
        if stage == "Won":
            convert_project(tx, who, lead["id"], ProjectInput(description=plan["handoff"]))
    elif lead["stage"] in {"Won", "Lost"}:
        fail("The linked CRM lead is already closed.", 409)
    elif lead["stage"] == "New":
        crm.update_lead(tx, who, lead["id"], LeadUpdate(title=lead["title"], stage="Contacted", notes=lead["notes"],
                                                        source=lead["source"], amount=Decimal(lead["amount_minor"]) / 100))


def advance(tx, who, item, form):
    kind, target = item["kind"], form.target
    plan = decode(item["details"])
    if target not in next_stages(item):
        fail("That transition is unavailable.", 409)
    if kind == "accounts" and target == "Engaging" and not event_rows(tx, who, item, "Stakeholder"):
        fail("Map at least one buying role before engagement.")
    if (kind, target) in {("campaigns", "Approved"), ("campaigns", "Published"), ("partners", "Approved"),
                          ("partners", "Active"), ("deals", "Proposal")}:
        ensure_approvals(tx, who, item)
    if kind == "campaigns" and target == "Published":
        if plan["scheduled"] > local_today(tx, who).isoformat():
            fail("The approved campaign's scheduled date has not arrived.", 409)
        if not any(row["revision"] == item["revision"] for row in event_rows(tx, who, item, "Publication receipt")):
            fail("Record the confirmed channel publication receipt first.")
    if kind == "partners" and target == "Active" and not event_rows(tx, who, item, "Enablement"):
        fail("Record a completed onboarding or enablement milestone first.")
    if kind == "deals":
        requirements = {
            "Discovery": ("need", "criteria"), "Solution fit": ("fit", "solution"),
            "Commercial design": ("budget", "authority", "timing", "forecast", "close", "price", "proposal"),
            "Negotiation": ("negotiation",),
        }
        if any(key not in plan for key in requirements.get(target, ())):
            fail("Complete the evidence needed for this deal stage.")
        change_deal(tx, who, item, form, plan)
    update(tx, who, RECORDS, item["id"], stage=target)
    emit(tx, who, item, "Stage · " + target, {"source": form.reason})
    if target == APPROVAL_STAGE.get(kind):
        notify_reviewers(tx, who, item)
    return {"stage": target}


def notify_reviewers(tx, who, item):
    roles = set().union(*(REVIEW_ROLES[action] for action in REVIEWS[item["kind"]]))
    marks = ", ".join("?" for _ in roles)
    members = tx.all(f"""SELECT user_id FROM memberships WHERE organization_id = ? AND active = 1
                         AND user_id <> ? AND role IN ({marks})""",
                     (who.organization_id, item["created_by"], *sorted(roles)))
    for reviewer in members:
        notice(tx, who, reviewer["user_id"], "Growth review requested", item["title"],
               f"growth?tab={item['kind']}&record={item['id']}")


def mount(api, Auth):
    tags = ["Growth agents"]

    @api.get(ROOT + "/catalogue", tags=tags)
    def catalogue(auth: Auth):
        _, who = auth
        crm.require(who.can("crm.write") or who.role == "finance_user")
        return {key: config for key, config in AGENTS.items() if can_read(who, key)}

    @api.get(ROOT + "/{kind}", tags=tags)
    def list_records(kind: Kind, auth: Auth, offset: Slice = 0):
        tx, who = auth
        predicate, args = scope(who, kind)
        result = rows(tx, who, RECORDS, columns="id, title, owner_id, customer_id, lead_id, stage, updated_at",
                      where=f"kind = ? AND ({predicate})", params=(kind, *args), order="updated_at DESC, id",
                      offset=offset, limit=25)
        groups = tx.all(f"""SELECT stage, COUNT(*) AS total FROM {RECORDS}
                             WHERE organization_id = ? AND kind = ? AND ({predicate}) GROUP BY stage""",
                        (who.organization_id, kind, *args))
        result["stages"] = {row["stage"]: row["total"] for row in groups}
        if kind == "deals":
            won = result["stages"].get("Won", 0)
            result["win_rate_percent"] = percent(won, won + result["stages"].get("Lost", 0))
            history = tx.all(f"""SELECT e.action, COUNT(DISTINCT e.record_id) AS total
                                 FROM {EVENTS} e JOIN {RECORDS} r ON r.organization_id = e.organization_id AND r.id = e.record_id
                                 WHERE e.organization_id = ? AND r.kind = ? AND ({predicate}) AND e.action LIKE 'Stage · %'
                                 GROUP BY e.action""", (who.organization_id, kind, *args))
            reached = {row["action"][len("Stage · "):]: row["total"] for row in history}
            reached["Qualify"] = result["total"]
            result["stage_conversion"] = {after: percent(reached.get(after, 0), reached.get(before, 0))
                                          for before, after in zip(AGENTS[kind]["stages"][:6], AGENTS[kind]["stages"][1:7])}
        return result

    @api.post(ROOT + "/{kind}", tags=tags, status_code=201)
    def create(kind: Kind, form: RecordForm, auth: Auth):
        tx, who = auth
        crm.require(who.can("crm.write"))
        owner = str(form.owner_id) if form.owner_id else who.user_id
        crm.require(owner == who.user_id or who.can("lead.assign"))
        crm.member_for(tx, who, owner, SALES_ROLES)
        customer, lead = None, None
        if kind == "accounts":
            if form.customer_id is None or form.lead_id:
                fail("Select the CRM account to plan around.")
            customer = crm.customer(tx, who, form.customer_id)["id"]
        elif kind == "deals":
            if form.lead_id is None or form.customer_id:
                fail("Select an active CRM opportunity.")
            linked = crm.lead(tx, who, form.lead_id)
            if linked["stage"] in {"Won", "Lost"}:
                fail("Select an open CRM lead.")
            if not linked["assigned_to"] or owner != linked["assigned_to"]:
                fail("Use the CRM lead's assigned owner for the deal plan.")
            lead, customer = linked["id"], linked["customer_id"]
        elif form.customer_id or form.lead_id:
            fail("Use the workflow's CRM handoff to link records.")
        plan = clean(AGENTS[kind]["fields"], form.details)
        stamp = timestamp()
        key = add(tx, who, RECORDS, kind=kind, title=form.title, owner_id=owner, customer_id=customer,
                  lead_id=lead, created_by=who.user_id, stage=AGENTS[kind]["stages"][0],
                  currency=linked["currency"] if lead else platform.organization(tx, who)["currency"],
                  revision=1, details=json.dumps(plan), created_at=stamp, updated_at=stamp)
        item = record(tx, who, kind, key)
        emit(tx, who, item, "Created", {})
        return {"id": key}

    @api.get(ROOT + "/{kind}/{key}", tags=tags)
    def detail(kind: Kind, key: UUID, auth: Auth, offset: Slice = 0):
        tx, who = auth
        item = record(tx, who, kind, key)
        history = rows(tx, who, EVENTS, where="record_id = ?", params=(str(key),), order="created_at DESC, id", offset=offset, limit=25)
        for event in history["items"]:
            event["details"] = decode(event["details"])
        found = approvals(tx, who, item)
        measured = metrics(tx, who, item)
        item["details"] = decode(item["details"])
        contacts = []
        variants = {}
        if kind == "campaigns":
            for row in event_rows(tx, who, item, "Performance"):
                sample = decode(row["details"])
                totals = variants.setdefault(sample["variant"], {"traffic": 0, "enquiries": 0, "spend": 0})
                for field in totals:
                    totals[field] += sample[field]
        if kind == "accounts":
            for row in event_rows(tx, who, item, "Stakeholder"):
                entry = decode(row["details"])
                entry["suppressed"] = bool(entry.get("email") and prospects.suppression(tx, who, entry["email"]))
                contacts.append(entry)
        return {**item, "stakeholders": contacts, "variants": variants, "history": history, "metrics": measured, "approvals": list(found),
                "connector_enabled": growth_connector.configured(who.organization_id), "targets": next_stages(item), "can_edit": edit_allowed(who, item), "can_revise": can_revise(item),
                "review_actions": [action for action in REVIEWS.get(kind, ()) if action not in found
                                   and who.role in REVIEW_ROLES[action] and who.user_id != item["created_by"]
                                   and who.user_id not in found.values() and item["stage"] == APPROVAL_STAGE.get(kind)]}

    def can_revise(item):
        if item["stage"] in TERMINAL and item["kind"] != "accounts":
            return False
        return (item["kind"], item["stage"]) not in {("campaigns", "Published"), ("campaigns", "Optimising"),
                                                     ("partners", "Active"), ("partners", "Review")}

    @api.get(ROOT + "/{kind}/{key}/brief", tags=tags)
    def brief(kind: Kind, key: UUID, auth: Auth):
        tx, who = auth
        item = record(tx, who, kind, key)
        plan = decode(item["details"])
        next_steps = next_stages(item)
        summaries = {
            "accounts": ("Priorities to validate", "priorities", "Relevant content", "content",
                         "Suggested touch", "plan"),
            "campaigns": ("Audience questions", "segment", "Claims requiring review", "claims",
                          "Editorial draft", "draft", "SEO draft", "seo", "Nurture draft", "nurture"),
            "deals": ("Discovery questions", "criteria", "Proposal draft", "proposal",
                      "Negotiation options", "negotiation", "Handoff notes", "handoff"),
            "partners": ("Fit rationale", "fit", "Partner proposition", "proposition",
                         "Commercial proposal", "commercial", "Onboarding and enablement", "onboarding"),
        }
        fields = summaries[kind]
        sections = [{"title": label, "text": plan.get(field) or "Add supporting evidence."}
                    for label, field in zip(fields[::2], fields[1::2])]
        if kind == "accounts":
            changes = event_rows(tx, who, item, "Account change")
            if changes:
                latest = decode(changes[0]["details"])
                sections.append({"title": "Latest verified account change", "text": latest["detail"],
                                 "source": latest["source"], "observed_on": latest["observed_on"]})
        return {"title": item["title"], "stage": item["stage"], "revision": item["revision"],
                "sections": sections, "next_steps": next_steps, "approvals": list(approvals(tx, who, item))}

    @api.put(ROOT + "/{kind}/{key}", tags=tags)
    def revise(kind: Kind, key: UUID, form: EditRecord, auth: Auth):
        tx, who = auth
        item = record(tx, who, kind, key)
        crm.require(edit_allowed(who, item))
        epoch(item, form.revision)
        if not can_revise(item):
            fail("These terms are locked for this stage. Record a new activity instead.", 409)
        stage = item["stage"]
        if stage == "Approved":
            stage = APPROVAL_STAGE[kind]
        if kind == "deals" and stage in {"Proposal", "Negotiation"}:
            stage = "Commercial design"
        item["revision"] += 1
        update(tx, who, RECORDS, key, details=json.dumps(clean(AGENTS[kind]["fields"], form.details)),
               revision=item["revision"], stage=stage)
        emit(tx, who, item, "Plan revised", {"stage": stage})
        if stage == APPROVAL_STAGE.get(kind):
            notify_reviewers(tx, who, item)
        return {"revision": item["revision"]}

    @api.post(ROOT + "/{kind}/{key}/log", tags=tags, status_code=201)
    def log_event(kind: Kind, key: UUID, form: LogGrowthEvent, auth: Auth):
        tx, who = auth
        item = record(tx, who, kind, key)
        epoch(item, form.revision)
        if form.observed_on > local_today(tx, who):
            fail("Choose a source date today or earlier.")
        count = tx.scalar(f"SELECT COUNT(*) FROM {EVENTS} WHERE organization_id = ? AND record_id = ?",
                          (who.organization_id, str(key)))
        if count >= 500:
            fail("This record has reached its activity entry limit.", 409)
        if form.action in REVIEWS.get(kind, ()):
            crm.require(who.role in REVIEW_ROLES[form.action] and who.user_id != item["created_by"])
            prior = approvals(tx, who, item)
            if item["stage"] != APPROVAL_STAGE[kind] or form.action in prior or who.user_id in prior.values():
                fail("This review needs a separate reviewer for the current revision.", 409)
            fields = ()
        else:
            crm.require(edit_allowed(who, item))
            fields = AGENTS[kind]["actions"].get(form.action)
            if kind == "campaigns" and form.action == "Publication receipt":
                ensure_approvals(tx, who, item)
                if item["stage"] != "Approved" or decode(item["details"])["scheduled"] > local_today(tx, who).isoformat():
                    fail("Publication requires approval and the scheduled date.", 409)
                fields = ()
            if fields is None:
                fail("Choose an activity for this agent.")
        details = clean(fields, form.details)
        if form.action == "Stakeholder":
            verified = details["certainty"] == "Verified contact"
            if verified != bool(details.get("email")):
                fail("Verified contacts require a sourced business email. Inferred roles have no contact address.")
            if verified and prospects.suppression(tx, who, details["email"]):
                fail("The business contact is suppressed.", 409)
        if form.action == "Performance" and (item["stage"] not in {"Published", "Optimising", "Completed"}
                                             or details["opt_out"] > details["sent"]):
            fail("Use published campaign totals, with opt-outs no higher than delivered messages.")
        if form.action == "Sourced revenue" and item["stage"] not in {"Active", "Review", "Offboarded"}:
            fail("Record actual partner revenue after activation.")
        if form.action in {"Performance", "Sourced revenue", "Publication receipt"}:
            for previous in event_rows(tx, who, item, form.action):
                if previous["revision"] == item["revision"] and decode(previous["details"]).get("source") == form.source:
                    fail("That source reference was already recorded for this activity.", 409)
        if form.action == "Close actual" and item["stage"] != "Negotiation":
            fail("Record actuals during negotiation, before closing.")
        if form.action == "Account change" or (form.action == "Engagement" and details["outcome"] == "Buying signal"):
            notice(tx, who, item["owner_id"], "Target account signal", details.get("next_step", details["detail"])[:120],
                   f"growth?tab=accounts&record={key}")
        return {"id": emit(tx, who, item, form.action, {**details, "source": form.source, "observed_on": form.observed_on.isoformat()})}

    @api.post(ROOT + "/{kind}/{key}/advance", tags=tags)
    def transition(kind: Kind, key: UUID, form: Transition, auth: Auth):
        tx, who = auth
        item = record(tx, who, kind, key)
        crm.require(edit_allowed(who, item))
        epoch(item, form.revision)
        return advance(tx, who, item, form)

    @api.post(ROOT + "/campaigns/{key}/publish", tags=tags)
    def publish(key: UUID, form: Transition, auth: Auth):
        tx, who = auth
        item = record(tx, who, "campaigns", key)
        crm.require(edit_allowed(who, item))
        epoch(item, form.revision)
        if item["stage"] == "Published":
            return {"stage": "Published"}
        if item["stage"] != "Approved" or form.target != "Published":
            fail("Only the approved campaign can be published.", 409)
        ensure_approvals(tx, who, item)
        plan = decode(item["details"])
        if plan["scheduled"] > local_today(tx, who).isoformat():
            fail("The approved campaign's scheduled date has not arrived.", 409)
        if plan["channel"] not in {"Web", "Social"}:
            fail("The publishing connector accepts only Web or Social assets.")
        reference = growth_connector.deliver("publish", f"campaign-{who.organization_id}-{key}", {
            "channel": plan["channel"], "title": item["title"], "content": plan["draft"],
            "seo": plan["seo"], "approved_revision": item["revision"],
        }, workspace_id=who.organization_id)
        emit(tx, who, item, "Publication receipt", {"source": reference, "observed_on": local_today(tx, who).isoformat()})
        return advance(tx, who, item, form)

    @api.post(ROOT + "/campaigns/{key}/enquiries", tags=tags, status_code=201)
    def enquiry(key: UUID, form: Enquiry, auth: Auth):
        tx, who = auth
        item = record(tx, who, "campaigns", key)
        crm.require(edit_allowed(who, item))
        crm.member_for(tx, who, form.owner_id, SALES_ROLES)
        email = clean_email(form.recipient)
        for event in event_rows(tx, who, item, "Enquiry routed"):
            previous = decode(event["details"])
            if previous["request_id"] == str(form.request_id):
                if previous["request_hash"] != prospects.hash_json(form.model_dump(mode="json")):
                    fail("This enquiry request ID is already in use.", 409)
                crm.lead(tx, who, previous["lead_id"])
                return {"lead_id": previous["lead_id"]}
        if item["stage"] not in {"Published", "Optimising", "Completed"}:
            fail("The campaign must be published before routing enquiries.", 409)
        age = (local_today(tx, who) - form.permission_date).days
        if not 0 <= age <= 90 or form.followup_at <= prospects.now():
            fail("Record recent permission and a future follow-up time.")
        if prospects.suppression(tx, who, email):
            fail("The address is suppressed.", 409)
        if tx.one("""SELECT id FROM prospect_runs WHERE organization_id = ? AND (recipient = ? OR company_key = ?)
                      AND state NOT IN ('Cancelled', 'Closed')""", (who.organization_id, email, prospects.normalized(form.company))):
            fail("A matching prospect workflow exists. Update that record before routing.", 409)
        prospects.check_crm_duplicate(tx, who, {"company_key": prospects.normalized(form.company), "recipient": email})
        lead = crm.create_lead(tx, who, LeadInput(title=(form.company + " enquiry")[:120],
            source=("Inbound · " + item["title"])[:160], notes=form.question, assigned_to=form.owner_id,
            customer=CustomerInput(name=form.company, email=email)), platform.organization(tx, who)["currency"])
        crm.add_followup(tx, who, FollowupInput(title="Respond to inbound enquiry", kind="Task", due_at=form.followup_at),
                         lead["customer_id"], lead["id"])
        emit(tx, who, item, "Enquiry routed", {"lead_id": lead["id"], "request_id": str(form.request_id),
             "request_hash": prospects.hash_json(form.model_dump(mode="json")), "source": form.permission_reference,
             "observed_on": form.permission_date.isoformat()})
        notice(tx, who, str(form.owner_id), "Inbound enquiry assigned", lead["title"], f"leads/{lead['id']}")
        return {"lead_id": lead["id"]}

    @api.post(ROOT + "/partners/{key}/referrals", tags=tags, status_code=201)
    def referral(key: UUID, form: PartnerReferral, auth: Auth):
        tx, who = auth
        item = record(tx, who, "partners", key)
        crm.require(edit_allowed(who, item))
        if item["stage"] not in {"Active", "Review"} or form.observed_on > local_today(tx, who):
            fail("Record an existing referral from an active partner with a valid date.")
        lead = crm.lead(tx, who, form.lead_id)
        if tx.one(f"""SELECT id FROM {EVENTS} WHERE organization_id = ? AND action = 'Referral' AND lead_id = ?""",
                  (who.organization_id, lead["id"])):
            fail("This lead has already been attributed to a partner.", 409)
        return {"id": emit(tx, who, item, "Referral", {"lead_id": lead["id"], "source": form.source,
                                                       "observed_on": form.observed_on.isoformat()})}

    @api.post(ROOT + "/suppression/contact", tags=tags)
    def suppress(form: SuppressContact, auth: Auth):
        tx, who = auth
        crm.require(who.can("crm.write"))
        recipient = clean_email(form.recipient)
        if not prospects.suppression(tx, who, recipient):
            add(tx, who, prospects.SUPPRESSION, recipient=recipient, actor_id=who.user_id,
                reason=form.reason, created_at=timestamp())
            crm.activity(tx, who, "Growth · Unsubscribe recorded", form.reason)
        return {"suppressed": True}


def clean_email(value):
    try:
        return normalize_email(value)
    except ValueError:
        fail("Enter a valid business email.")
