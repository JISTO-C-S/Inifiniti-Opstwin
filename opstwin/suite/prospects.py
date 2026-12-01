"""Auditable, human-approved prospect-to-meeting execution."""
import csv
import hashlib
import io
import json
import unicodedata
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid5

from fastapi import HTTPException
from pydantic import AwareDatetime, Field, StringConstraints, ValidationError, field_validator

from .. import crm, platform
from ..security import SALES_ROLES
from ..models import CustomerInput, FollowupInput, Form, LeadInput, Name, Short, amount_minor, normalize_email, timestamp
from . import growth_connector
from .communication import Meeting, save_meeting
from .shared import Money, Slice, add, get, local_today, notice, rows, update

PREFIX = "/suite/prospects"
RUNS = "prospect_runs"
PROFILES = "prospect_profiles"
EVENTS = "prospect_events"
SUPPRESSION = "prospect_suppression"
VERSION = 1
MAX_AGE = timedelta(days=90)
APPROVAL_WINDOW = timedelta(hours=48)
REVIEWERS = {"owner", "admin", "sales_manager"}
EDITABLE = {"Needs evidence", "Draft ready", "Awaiting approval", "Approved"}
TERMINAL = {"Cancelled", "Suppressed", "Meeting scheduled", "Closed"}
Text = Annotated[str, StringConstraints(min_length=1, max_length=2000, strip_whitespace=True)]
Reference = Annotated[str, StringConstraints(min_length=1, max_length=160, strip_whitespace=True)]


class Profile(Form):
    name: Name
    industry: Name
    region: Name
    revenue_target: Money
    exclusions: Short = ""
    campaign: Short = ""
    providers: Short = ""


class Start(Form):
    request_id: UUID
    profile_id: UUID
    company: Name
    recipient: str


class Evidence(Form):
    revision: int = Field(ge=0)

    source_url: str
    source_date: date
    industry: Short = ""
    region: Short = ""
    evidence: Text
    contact_allowed: bool
    business_role: Short = ""
    permission_reference: Short = ""
    intent_signal: Short = ""
    intent_kind: Literal["None", "Public buying signal", "Confirmed enquiry"] = "None"
    contact_verified: bool = False
    acquisition_cost: Money | None = None

    @field_validator("source_url")
    @classmethod
    def https_source(cls, value):
        value = value.strip()
        try:
            parsed = urlsplit(value)
            if (len(value) > 600 or parsed.scheme != "https" or not parsed.hostname or
                    parsed.username is not None or parsed.password is not None or
                    any(char.isspace() or ord(char) < 32 for char in value)):
                raise ValueError()
        except ValueError:
            raise ValueError("Enter an HTTPS source URL without credentials.") from None
        return value


class Revision(Form):
    revision: int = Field(ge=1)


class Draft(Revision):
    draft: Text
    sequence: Literal["Single touch", "Email then manual review", "Call brief then manual review"] | None = None
    call_brief: Text | None = None


class Approval(Revision):
    decision: Literal["Approve", "Return"]
    reason: Text


class Send(Revision):
    delivery_reference: Reference


class Reply(Form):
    kind: Literal["Interested", "Not interested", "Opt out", "Complaint"]
    evidence_reference: Reference
    due_at: AwareDatetime | None = None


class ScheduleReview(Form):
    due_at: AwareDatetime


class Reason(Form):
    reason: Text


class Pause(Reason):
    paused: bool


def now():
    return datetime.now(timezone.utc)


def hash_json(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def normalized(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def allowed(tx, who, key):
    crm.require(who.can("crm.write"))
    run = get(tx, who, RUNS, key, "Prospect workflow")
    if who.role not in REVIEWERS and run["created_by"] != who.user_id:
        raise HTTPException(404, "Prospect workflow not found.")
    return run


def event(tx, who, run, action, detail="", evidence=None):
    add(tx, who, EVENTS, run_id=run["id"], actor_id=who.user_id, action=action, detail=detail,
        evidence=json.dumps(evidence or {}, ensure_ascii=False), created_at=timestamp())
    crm.activity(tx, who, f"Prospect workflow · {action}", f"{run['company']} · {run['id']}")


def update_run(tx, who, run, **values):
    update(tx, who, RUNS, run["id"], updated_at=timestamp(), **values)
    return allowed(tx, who, run["id"])


def require_state(run, *current):
    if run["paused"] or run["state"] not in current:
        raise HTTPException(409, "This action is unavailable in the current workflow state.")


def require_revision(run, revision):
    if revision != run["revision"]:
        raise HTTPException(409, "The draft changed. Refresh and review the latest version.")


def disclosure(run):
    fields = ("revision", "recipient", "draft", "source_url", "source_date", "evidence", "contact_allowed")
    result = {k: run[k] for k in fields}
    if run["intelligence"] != "{}":
        result["intelligence"] = json.loads(run["intelligence"])
    return result


def suppression(tx, who, recipient):
    return tx.one("SELECT id FROM prospect_suppression WHERE organization_id = ? AND recipient = ?",
                  (who.organization_id, recipient)) is not None


def require_contact(tx, who, run):
    intelligence = json.loads(run["intelligence"])
    if intelligence and not intelligence["eligible"]:
        raise HTTPException(409, "Verify business contact data and record permission before routing or outreach.")
    if not run["contact_allowed"] or suppression(tx, who, run["recipient"]):
        raise HTTPException(409, "Contact is blocked by permission or the workspace opt-out list.")
    if local_today(tx, who) - date.fromisoformat(run["source_date"]) > MAX_AGE:
        raise HTTPException(409, "Source evidence is older than 90 days. Update the evidence and request a new review.")


def approval_current(tx, who, run):
    reviewer = tx.one("""SELECT user_id FROM memberships WHERE organization_id = ? AND user_id = ?
                         AND active = 1 AND role IN ('owner', 'admin', 'sales_manager')""",
                      (who.organization_id, run["approved_by"]))
    return bool(reviewer and run["expires_at"] and run["expires_at"] > timestamp(now()) and
                run["approval_hash"] == hash_json(disclosure(run)))


def run_scope(who):
    return ("1 = 1", ()) if who.role in REVIEWERS else ("created_by = ?", (who.user_id,))


def present(tx, who, run):
    mine = run["created_by"] == who.user_id
    reviewer = who.role in REVIEWERS and not mine
    current = run["state"]
    paused = bool(run["paused"])
    expired = current == "Approved" and not approval_current(tx, who, run)
    blocked = suppression(tx, who, run["recipient"])
    state = "Suppressed" if blocked and current in EDITABLE | {"Outreach sent", "Follow-up pending"} else current
    actions = []
    intelligence = json.loads(run["intelligence"])
    if not blocked and mine and not paused and current == "Draft ready" and intelligence.get("eligible") and not run["crm_lead_id"]:
        actions.append("route")
    if not blocked and (mine or reviewer):
        actions.append("opt-out")
    if state not in TERMINAL:
        if mine or reviewer:
            actions.extend(["cancel", "resume" if paused else "pause"])
        if not paused:
            if state in EDITABLE and mine:
                actions.append("evidence")
            if state in {"Draft ready", "Awaiting approval", "Approved"} and mine:
                actions.append("draft")
            if mine and (state == "Draft ready" or state == "Approved" and expired):
                actions.append("submit")
            if state == "Awaiting approval" and reviewer:
                actions.append("review")
            if state == "Approved" and mine and not expired:
                actions.append("sent")
                if growth_connector.configured(who.organization_id) and intelligence.get("eligible"):
                    actions.append("deliver")
            if mine and state == "Outreach sent" and not run["crm_followup_id"]:
                actions.append("schedule-review")
            if state in {"Outreach sent", "Follow-up pending"} and (mine or reviewer):
                actions.append("reply")
            if state == "Follow-up pending" and (mine or reviewer):
                actions.append("meeting")
    fields = ("id", "profile_id", "workflow_version", "company", "recipient", "source_url", "source_date", "evidence",
              "industry", "region", "score", "draft", "revision", "response_kind", "response_evidence",
              "crm_lead_id", "crm_followup_id", "meeting_id", "expires_at", "sent_reference", "updated_at")
    return {**{k: run[k] for k in fields}, "paused": paused, "expired": expired, "actions": actions,
            "intelligence": intelligence, "acquisition_cost": run["acquisition_cost"], "cost_currency": run["cost_currency"],
            "state": state, "checks": json.loads(run["score_checks"]), "contact_allowed": bool(run["contact_allowed"])}


def collect(tx, who, run, evidence):
    profile = get(tx, who, PROFILES, run["profile_id"], "Target profile")
    age = local_today(tx, who) - evidence.source_date
    if age < timedelta():
        raise HTTPException(422, "The source date cannot be in the future.")
    checks = [
        ("Industry matches", normalized(evidence.industry) == normalized(profile["industry"]), 40),
        ("Region matches", normalized(evidence.region) == normalized(profile["region"]), 30),
        ("Source is no more than 90 days old", age <= MAX_AGE, 30),
    ]
    score = sum(points for _, passed, points in checks if passed)
    if evidence.intent_kind != "None" and not evidence.intent_signal:
        raise HTTPException(422, "Record the source-backed buying signal.")
    criteria = json.loads(profile["criteria"])
    terms = [normalized(term) for term in criteria.get("exclusions", "").split(",") if normalized(term)]
    excluded = any(term in {run["company_key"], normalized(evidence.industry), normalized(evidence.region)}
                   or run["recipient"].endswith("@" + term) for term in terms)
    verified = evidence.contact_verified and bool(evidence.business_role and evidence.permission_reference)
    fit = round(100 * sum(points for _, ok, points in checks[:2] if ok) / 70)
    eligible = (score == 100 and verified and evidence.contact_allowed and not excluded and
                not suppression(tx, who, run["recipient"]))
    intelligence = {
        "eligible": eligible, "verified": verified, "excluded": excluded, "fit_score": fit,
        "intent_score": {"Public buying signal": 50, "Confirmed enquiry": 100}.get(evidence.intent_kind)
                        if evidence.intent_signal else None,
        "intent_kind": evidence.intent_kind,
        "intent_signal": evidence.intent_signal, "business_role": evidence.business_role,
        "permission_reference": evidence.permission_reference,
        "next_step": ("Route to CRM and prepare a relevant draft" if eligible else
                      "Exclude from outreach" if excluded else "Verify fit, contact and permission"),
    }
    # Prior API clients can retain the legacy approval flow on an existing profile.
    legacy = not criteria and not (run["intelligence"] != "{}" or evidence.business_role or evidence.contact_verified or
                                    evidence.permission_reference or evidence.intent_signal or evidence.acquisition_cost is not None)
    passed = eligible or (legacy and score == 100 and evidence.contact_allowed and not suppression(tx, who, run["recipient"]))
    draft = (f"Hello {run['company']} team,\n\nWould you be open to a short conversation about your current "
             "priorities and whether there is a useful next step together? If this is not relevant, please let "
             "us know and we will close the loop.\n\nThank you.")
    return update_run(tx, who, run, source_url=evidence.source_url, industry=evidence.industry, region=evidence.region, evidence=evidence.evidence,
                      intelligence=json.dumps(intelligence) if not legacy else "{}",
                      acquisition_cost=amount_minor(evidence.acquisition_cost) if evidence.acquisition_cost is not None else None,
                      cost_currency=platform.organization(tx, who)["currency"] if evidence.acquisition_cost is not None else None,
                      source_date=evidence.source_date.isoformat(), contact_allowed=int(evidence.contact_allowed),
                      score=score, score_checks=json.dumps(checks), state="Draft ready" if passed else "Needs evidence",
                      draft=draft if passed else "", revision=run["revision"] + 1,
                      approval_hash=None, approved_by=None, expires_at=None)


def check_crm_duplicate(tx, who, run):
    # CRM account names are free text. Match normalized organization names and email addresses, including archived accounts.
    candidates = tx.all("SELECT name, email FROM customers WHERE organization_id = ?", (who.organization_id,))
    if any(normalized(row["name"]) == run["company_key"] or (row["email"] or "").lower() == run["recipient"] for row in candidates):
        raise HTTPException(409, "A matching CRM account already exists. Resolve the duplicate in CRM before recording a new prospect.")



class RouteProspect(Form):
    owner_id: UUID
    due_at: AwareDatetime | None = None


def start_run(tx, who, form):
    crm.require(who.can("crm.write"))
    try:
        recipient = normalize_email(form.recipient)
    except ValueError:
        raise HTTPException(422, "Enter a valid recipient email address.") from None
    fingerprint = hash_json({**form.model_dump(mode="json"), "recipient": recipient})
    repeat = tx.one("SELECT id, request_hash, created_by FROM prospect_runs WHERE organization_id = ? AND request_id = ?",
                    (who.organization_id, str(form.request_id)))
    if repeat:
        if repeat["request_hash"] != fingerprint or repeat["created_by"] != who.user_id:
            raise HTTPException(409, "This request ID is already in use.")
        return present(tx, who, allowed(tx, who, repeat["id"]))
    get(tx, who, PROFILES, form.profile_id, "Target profile")
    company_key = normalized(form.company)
    duplicate = tx.one("""SELECT id FROM prospect_runs WHERE organization_id = ?
                        AND (company_key = ? OR recipient = ?) AND state NOT IN ('Cancelled', 'Closed')""",
                       (who.organization_id, company_key, recipient))
    if duplicate or suppression(tx, who, recipient):
        raise HTTPException(409, "A matching workflow exists or the contact is suppressed.")
    check_crm_duplicate(tx, who, {"company_key": company_key, "recipient": recipient})
    stamp = timestamp()
    key = add(tx, who, RUNS, profile_id=str(form.profile_id), created_by=who.user_id, request_id=str(form.request_id),
              request_hash=fingerprint, workflow_version=VERSION, company=form.company, company_key=company_key,
              recipient=recipient, source_url="", source_date="", industry="", region="", evidence="",
              contact_allowed=0, score=0, score_checks="[]", draft="", revision=0, state="Needs evidence",
              created_at=stamp, updated_at=stamp)
    run = allowed(tx, who, key)
    event(tx, who, run, "Started", evidence={"profile_id": run["profile_id"], "workflow_version": VERSION})
    return present(tx, who, run)


def route_lead(tx, who, run, owner):
    check_crm_duplicate(tx, who, run)
    lead = crm.create_lead(tx, who, LeadInput(
        title=f"{run['company']} prospect"[:120], source="Prospect workflow",
        notes=f"Workflow {run['id']}\nSource: {run['source_url']}",
        assigned_to=owner, customer=CustomerInput(name=run["company"], email=run["recipient"], industry=run["industry"]),
    ), platform.organization(tx, who)["currency"])
    return lead["id"]


class ProspectImport(Form):
    request_id: UUID
    profile_id: UUID
    provider: Name
    csv_data: Annotated[str, StringConstraints(min_length=1, max_length=50000)]


CSV_FIELDS = ("company", "recipient", "source_url", "source_date", "industry", "region", "business_role",
              "evidence", "permission_reference", "contact_allowed", "contact_verified")
CSV_OPTIONAL = ("intent_kind", "intent_signal", "acquisition_cost")


def import_prospects(tx, who, form):
    crm.require(who.can("crm.write"))
    profile = get(tx, who, PROFILES, form.profile_id, "Target profile")
    allowed_providers = {normalized(value) for value in json.loads(profile["criteria"]).get("providers", "").split(",")}
    if normalized(form.provider) not in allowed_providers:
        raise HTTPException(422, "Choose a provider approved in the target profile.")
    request = str(form.request_id)
    digest = hash_json(form.model_dump(mode="json"))
    previous = tx.one("""SELECT request_hash, results, created_by FROM prospect_intake_batches
                         WHERE organization_id = ? AND request_id = ?""", (who.organization_id, request))
    if previous:
        if previous["request_hash"] != digest or previous["created_by"] != who.user_id:
            raise HTTPException(409, "This import request ID is already in use.")
        return json.loads(previous["results"])
    try:
        reader = csv.DictReader(io.StringIO(form.csv_data.lstrip("\ufeff"), newline=""), strict=True)
        columns = reader.fieldnames or []
        if len(columns) != len(set(columns)) or not set(CSV_FIELDS) <= set(columns) <= set(CSV_FIELDS + CSV_OPTIONAL):
            raise HTTPException(422, "Use the required CSV headings shown in the import form.")
        candidates = list(reader)
    except csv.Error:
        raise HTTPException(422, "Use a valid CSV document.") from None
    if not 1 <= len(candidates) <= 50:
        raise HTTPException(422, "Import between 1 and 50 candidates at a time.")
    result = {"accepted": 0, "duplicates": 0, "attempted": len(candidates), "rows": []}
    today = local_today(tx, who)
    for position, row in enumerate(candidates, 1):
        outcome = {"row": position}
        result["rows"].append(outcome)
        if None in row or None in row.values():
            outcome["status"] = "Invalid number of columns"
            continue
        try:
            start = Start(request_id=uuid5(form.request_id, str(position)), profile_id=form.profile_id,
                          company=row.pop("company"), recipient=normalize_email(row.pop("recipient")))
            evidence = Evidence(revision=0, **{key: value for key, value in row.items()
                                               if value != "" or key in CSV_FIELDS})
            if evidence.source_date > today or (evidence.intent_kind != "None" and not evidence.intent_signal):
                raise ValueError()
        except (ValidationError, ValueError):
            outcome["status"] = "Invalid company, contact or evidence"
            continue
        if suppression(tx, who, start.recipient):
            outcome["status"] = "Suppressed"
            continue
        try:
            run = start_run(tx, who, start)
        except HTTPException as error:
            if error.status_code != 409:
                raise
            result["duplicates"] += 1
            outcome["status"] = "Duplicate"
            continue
        raw = allowed(tx, who, run["id"])
        saved = collect(tx, who, raw, evidence)
        event(tx, who, saved, "Approved provider import", form.provider,
              {"source_url": saved["source_url"], "source_date": saved["source_date"]})
        result["accepted"] += 1
        outcome.update(status=saved["state"], id=saved["id"])
    add(tx, who, "prospect_intake_batches", request_id=request, request_hash=digest, created_by=who.user_id,
        profile_id=str(form.profile_id), provider=form.provider, attempted=result["attempted"],
        duplicates=result["duplicates"], results=json.dumps(result), created_at=timestamp())
    crm.activity(tx, who, "Prospect provider import", f"{form.provider} · {result['accepted']} accepted")
    return result


def prospect_metrics(tx, who):
    predicate, args = run_scope(who)
    totals = tx.all(f"""SELECT state, intelligence, cost_currency, acquisition_cost, sent_reference, response_kind, meeting_id,
                         (SELECT l.stage FROM leads l WHERE l.organization_id = r.organization_id AND l.id = r.crm_lead_id
                          AND l.archived_at IS NULL) AS lead_stage
                         FROM {RUNS} r WHERE organization_id = ? AND {predicate}""", (who.organization_id, *args))
    intelligence = [json.loads(run["intelligence"]) for run in totals if run["intelligence"] != "{}"]
    qualified = sum(row["eligible"] for row in intelligence)
    sent = sum(bool(row["sent_reference"]) for row in totals)
    numerator = sum(row["response_kind"] == "Interested" for row in totals)
    batch = tx.one(f"""SELECT COALESCE(SUM(attempted), 0) AS attempted, COALESCE(SUM(duplicates), 0) AS duplicates
                        FROM prospect_intake_batches WHERE organization_id = ? AND {predicate}""",
                   (who.organization_id, *args))
    costs = {}
    for row in totals:
        if row["cost_currency"]:
            stored = costs.setdefault(row["cost_currency"], {"cost_minor": 0, "qualified": 0})
            stored["cost_minor"] += row["acquisition_cost"]
            stored["qualified"] += json.loads(row["intelligence"]).get("eligible", False)
    return {"opportunities_won": sum(row["lead_stage"] == "Won" for row in totals),
            "opportunities_linked": sum(row["lead_stage"] is not None for row in totals), "assessed": len(intelligence), "verified": sum(row["verified"] for row in intelligence),
            "qualified": qualified, "fit_average": round(sum(row["fit_score"] for row in intelligence) / len(intelligence), 1)
                                                  if intelligence else None,
            "sent": sent, "positive_replies": numerator,
            "complaints": sum(row["response_kind"] == "Complaint" for row in totals),
            "opt_outs": sum(row["response_kind"] == "Opt out" for row in totals),
            "meetings": sum(bool(row["meeting_id"]) for row in totals), "costs": costs, **batch}

def mount(api, Auth):
    @api.get(PREFIX + "/metrics", tags=["Prospect workflows"])
    def metrics(auth: Auth):
        tx, who = auth
        crm.require(who.can("crm.write"))
        return prospect_metrics(tx, who)

    @api.post(PREFIX + "/imports", status_code=201, tags=["Prospect workflows"])
    def intake(form: ProspectImport, auth: Auth):
        return import_prospects(*auth, form)

    @api.get(PREFIX + "/profiles", tags=["Prospect workflows"])
    def profiles(auth: Auth, offset: Slice = 0):
        tx, who = auth
        crm.require(who.can("crm.write"))
        return rows(tx, who, PROFILES, columns="id, name, industry, region, revenue_target_minor, currency, criteria",
                    order="created_at DESC, id", offset=offset)

    @api.post(PREFIX + "/profiles", status_code=201, tags=["Prospect workflows"])
    def create_profile(form: Profile, auth: Auth):
        tx, who = auth
        crm.require(who.role in REVIEWERS)
        key = add(tx, who, PROFILES, name=form.name, industry=form.industry, region=form.region,
                  criteria=json.dumps({"exclusions": form.exclusions, "campaign": form.campaign, "providers": form.providers})
                  if {"exclusions", "campaign", "providers"} & form.model_fields_set else "{}",
                  revenue_target_minor=amount_minor(form.revenue_target), currency=platform.organization(tx, who)["currency"],
                  created_by=who.user_id, created_at=timestamp())
        crm.activity(tx, who, "Prospect target profile created", form.name)
        return {"id": key}

    @api.get(PREFIX + "/definition", tags=["Prospect workflows"])
    def definition(auth: Auth):
        _, who = auth
        crm.require(who.can("crm.write"))
        return {
            "process_id": "prospect-to-meeting",
            "version": VERSION,
            "trigger": "User starts a run",
            "steps": [
                {"name": "Record source and contact permission", "owner": "Operator"},
                {"name": "Score fit and generate draft", "owner": "OpsTwin"},
                {"name": "Create CRM lead and route approval", "owner": "OpsTwin"},
                {"name": "Approve exact recipient and draft", "owner": "Independent sales reviewer"},
                {"name": "Record delivery and classify reply", "owner": "Operator"},
                {"name": "Create CRM follow-up", "owner": "OpsTwin"},
                {"name": "Confirm meeting details", "owner": "Operator"},
                {"name": "Record meeting and close reminder", "owner": "OpsTwin"},
            ],
        }

    @api.get(PREFIX + "/runs", tags=["Prospect workflows"])
    def index(auth: Auth, offset: Slice = 0, review_queue: bool = False):
        tx, who = auth
        crm.require(who.can("crm.write"))
        scope, params = run_scope(who)
        if review_queue:
            crm.require(who.role in REVIEWERS)
            scope += " AND state = 'Awaiting approval' AND paused = 0 AND created_by <> ?"
            params += (who.user_id,)
        result = rows(tx, who, RUNS, where=scope, params=params, order="updated_at DESC, id", offset=offset, limit=25)
        result["items"] = [present(tx, who, run) for run in result["items"]]
        return result

    @api.post(PREFIX + "/runs", status_code=201, tags=["Prospect workflows"])
    def start(form: Start, auth: Auth):
        tx, who = auth
        return start_run(tx, who, form)

    @api.get(PREFIX + "/runs/{key}", tags=["Prospect workflows"])
    def detail(key: UUID, auth: Auth, offset: Slice = 0):
        tx, who = auth
        run = allowed(tx, who, key)
        history = crm.page(tx, "e.action, e.detail, e.evidence, e.created_at, u.name AS actor",
                           "FROM prospect_events e JOIN users u ON u.id = e.actor_id",
                           "e.organization_id = ? AND e.run_id = ?", (who.organization_id, str(key)),
                           "e.created_at DESC, e.id DESC", 25, offset)
        for item in history["items"]:
            item["evidence"] = json.loads(item["evidence"])
        return {**present(tx, who, run), "history": history}

    @api.put(PREFIX + "/runs/{key}/evidence", tags=["Prospect workflows"])
    def record_evidence(key: UUID, form: Evidence, auth: Auth):
        tx, who = auth
        run = allowed(tx, who, key)
        crm.require(run["created_by"] == who.user_id)
        require_state(run, *EDITABLE)
        require_revision(run, form.revision)
        saved = collect(tx, who, run, form)
        event(tx, who, saved, "Evidence assessed", f"{saved['score']}/100 · {saved['state']}",
              {**disclosure(saved), "checks": json.loads(saved["score_checks"])})
        return present(tx, who, saved)

    @api.post(PREFIX + "/runs/{key}/route", tags=["Prospect workflows"])
    def route(key: UUID, form: RouteProspect, auth: Auth):
        tx, who = auth
        run = allowed(tx, who, key)
        crm.require(run["created_by"] == who.user_id)
        if run["crm_lead_id"]:
            return present(tx, who, run)
        require_state(run, "Draft ready")
        require_contact(tx, who, run)
        crm.require(json.loads(run["intelligence"]).get("eligible"), "Complete the prospect intelligence checks first.")
        crm.member_for(tx, who, form.owner_id, SALES_ROLES)
        if form.due_at and form.due_at <= now():
            raise HTTPException(422, "Choose a future follow-up time.")
        lead_id = route_lead(tx, who, run, form.owner_id)
        if form.due_at:
            lead = crm.lead(tx, who, lead_id)
            crm.add_followup(tx, who, FollowupInput(title="Review qualified prospect", kind="Task", due_at=form.due_at),
                             lead["customer_id"], lead_id)
        saved = update_run(tx, who, run, crm_lead_id=lead_id)
        event(tx, who, saved, "Qualified lead routed", evidence={"lead_id": lead_id, "owner_id": str(form.owner_id)})
        notice(tx, who, str(form.owner_id), "Qualified prospect assigned", run["company"], f"leads/{lead_id}")
        return present(tx, who, saved)

    @api.put(PREFIX + "/runs/{key}/draft", tags=["Prospect workflows"])
    def revise(key: UUID, form: Draft, auth: Auth):
        tx, who = auth
        run = allowed(tx, who, key)
        crm.require(run["created_by"] == who.user_id)
        require_state(run, "Draft ready", "Awaiting approval", "Approved")
        require_revision(run, form.revision)
        require_contact(tx, who, run)
        intel = json.loads(run["intelligence"])
        if intel:
            intel["sequence"] = form.sequence or "Single touch"
            intel["call_brief"] = form.call_brief
            if form.sequence == "Call brief then manual review" and not form.call_brief:
                raise HTTPException(422, "Provide the sourced call brief before submitting this sequence.")
        if form.draft == run["draft"] and intel == json.loads(run["intelligence"]):
            return present(tx, who, run)
        saved = update_run(tx, who, run, draft=form.draft, revision=run["revision"] + 1,
                           intelligence=json.dumps(intel), state="Draft ready",
                           approved_by=None, approval_hash=None, expires_at=None)
        event(tx, who, saved, "Draft revised", evidence=disclosure(saved))
        return present(tx, who, saved)

    @api.post(PREFIX + "/runs/{key}/submit", tags=["Prospect workflows"])
    def submit(key: UUID, form: Revision, auth: Auth):
        tx, who = auth
        run = allowed(tx, who, key)
        crm.require(run["created_by"] == who.user_id)
        require_revision(run, form.revision)
        if run["state"] == "Awaiting approval" and not run["paused"]:
            require_contact(tx, who, run)
            return present(tx, who, run)
        require_state(run, "Draft ready", "Approved")
        if run["state"] == "Approved" and approval_current(tx, who, run):
            raise HTTPException(409, "This approval is still valid.")
        require_contact(tx, who, run)
        approvers = tx.all("""SELECT user_id FROM memberships WHERE organization_id = ? AND active = 1
                              AND role IN ('owner', 'admin', 'sales_manager') AND user_id <> ?""",
                           (who.organization_id, who.user_id))
        if not approvers:
            raise HTTPException(409, "Add another active owner, admin or sales manager to review this draft.")
        lead_id = run["crm_lead_id"]
        if not lead_id:
            lead_id = route_lead(tx, who, run, UUID(who.user_id))
        elif who.can("crm.all"):
            crm.lead(tx, who, lead_id)
        saved = update_run(tx, who, run, crm_lead_id=lead_id, state="Awaiting approval",
                           approval_hash=None, approved_by=None, expires_at=None)
        event(tx, who, saved, "Review requested", evidence={**disclosure(saved), "lead_id": lead_id})
        for reviewer in approvers:
            notice(tx, who, reviewer["user_id"], "Prospect draft awaiting approval", saved["company"], f"prospects?run={key}")
        return present(tx, who, saved)

    @api.post(PREFIX + "/runs/{key}/review", tags=["Prospect workflows"])
    def review(key: UUID, form: Approval, auth: Auth):
        tx, who = auth
        run = allowed(tx, who, key)
        crm.require(who.role in REVIEWERS and who.user_id != run["created_by"], "A separate authorized reviewer is required.")
        require_state(run, "Awaiting approval")
        require_revision(run, form.revision)
        require_contact(tx, who, run)
        evidence = disclosure(run)
        expires = timestamp(now() + APPROVAL_WINDOW) if form.decision == "Approve" else None
        digest = hash_json(evidence) if expires else None
        saved = update_run(tx, who, run, state="Approved" if expires else "Draft ready",
                           approved_by=who.user_id if expires else None, approval_hash=digest, expires_at=expires)
        event(tx, who, saved, "Approved" if expires else "Returned for revision", form.reason,
              {**evidence, "approval_hash": digest, "expires_at": expires, "reviewer_role": who.role,
               "workflow_version": VERSION, "authorized_action": "Manual delivery of this draft"})
        notice(tx, who, run["created_by"], "Prospect draft " + ("approved" if expires else "returned"),
               run["company"], f"prospects?run={key}")
        return present(tx, who, saved)

    def verify_approval(tx, who, run):
        require_contact(tx, who, run)
        if not approval_current(tx, who, run):
            raise HTTPException(409, "Approval is missing, expired or revoked. Request another review.")

    @api.post(PREFIX + "/runs/{key}/sent", tags=["Prospect workflows"])
    def record_sent(key: UUID, form: Send, auth: Auth):
        tx, who = auth
        run = allowed(tx, who, key)
        crm.require(run["created_by"] == who.user_id)
        require_revision(run, form.revision)
        if run["sent_reference"] == form.delivery_reference:
            return present(tx, who, run)
        require_state(run, "Approved")
        verify_approval(tx, who, run)
        return save_delivery(tx, who, run, form.delivery_reference, "Manual delivery recorded")

    @api.post(PREFIX + "/runs/{key}/deliver", tags=["Prospect workflows"])
    def deliver_run(key: UUID, form: Revision, auth: Auth):
        tx, who = auth
        run = allowed(tx, who, key)
        crm.require(run["created_by"] == who.user_id)
        require_revision(run, form.revision)
        if run["sent_reference"]:
            return present(tx, who, run)
        require_state(run, "Approved")
        verify_approval(tx, who, run)
        intel = json.loads(run["intelligence"])
        crm.require(intel.get("eligible"), "Verify the recipient and recorded permission before connector delivery.")
        crm.lead(tx, who, run["crm_lead_id"])
        cutoff = timestamp(now() - timedelta(hours=24))
        recent = tx.scalar("""SELECT COUNT(*) FROM prospect_events WHERE organization_id = ?
                              AND action = 'Connector delivery recorded' AND created_at >= ?""",
                           (who.organization_id, cutoff))
        if recent >= 25:
            raise HTTPException(429, "This workspace has reached its connector outreach limit for the last 24 hours.")
        prior = tx.one("""SELECT 1 FROM prospect_runs WHERE organization_id = ? AND recipient = ?
                          AND id <> ? AND sent_reference IS NOT NULL AND updated_at >= ?""",
                       (who.organization_id, run["recipient"], str(key), cutoff))
        if prior:
            raise HTTPException(409, "This contact already has a recent outreach delivery.")
        operation = f"outreach-{who.organization_id}-{key}"
        reference = growth_connector.deliver("outreach", operation, {
            "recipient": run["recipient"], "message": run["draft"],
            "permission_reference": intel["permission_reference"], "approved_revision": run["revision"],
        }, workspace_id=who.organization_id)
        return save_delivery(tx, who, run, reference, "Connector delivery recorded")

    def save_delivery(tx, who, run, reference, action):
        lead = crm.lead(tx, who, run["crm_lead_id"])
        if lead["stage"] == "New":
            tx.execute("UPDATE leads SET stage = 'Contacted', updated_at = ?, updated_by = ? WHERE organization_id = ? AND id = ?",
                       (timestamp(), who.user_id, who.organization_id, lead["id"]))
            crm.activity(tx, who, "Lead stage changed", "New → Contacted", lead["customer_id"], lead["id"])
        saved = update_run(tx, who, run, sent_reference=reference, state="Outreach sent")
        event(tx, who, saved, action, evidence={
            "reference": reference, "revision": run["revision"], "approval_hash": run["approval_hash"],
        })
        return present(tx, who, saved)

    def opt_out(tx, who, run, reason, response_kind="Opt out"):
        if suppression(tx, who, run["recipient"]):
            return present(tx, who, run)
        add(tx, who, SUPPRESSION, recipient=run["recipient"], actor_id=who.user_id, reason=reason, created_at=timestamp())
        saved = update_run(tx, who, run, state="Suppressed", paused=0, approval_hash=None,
                           approved_by=None, expires_at=None, response_kind=response_kind, response_evidence=reason)
        close_followup(tx, who, run, "Contact opted out")
        event(tx, who, saved, "Complaint recorded" if response_kind == "Complaint" else "Opt-out recorded", evidence={"reference": reason})
        return present(tx, who, saved)

    def close_followup(tx, who, run, note):
        if run["crm_followup_id"]:
            try:
                crm.complete_followup(tx, who, run["crm_followup_id"], note)
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
                # Authorization to close the linked workflow grants access only to its own generated reminder.
                tx.execute("""UPDATE followups SET completed_at = ?, completion_note = ?
                              WHERE organization_id = ? AND id = ? AND completed_at IS NULL""",
                           (timestamp(), note, who.organization_id, run["crm_followup_id"]))

    @api.post(PREFIX + "/runs/{key}/schedule-review", tags=["Prospect workflows"])
    def schedule_review(key: UUID, form: ScheduleReview, auth: Auth):
        tx, who = auth
        run = allowed(tx, who, key)
        crm.require(run["created_by"] == who.user_id)
        require_state(run, "Outreach sent")
        require_contact(tx, who, run)
        if run["crm_followup_id"]:
            return present(tx, who, run)
        if form.due_at <= now():
            raise HTTPException(422, "Choose a future time for the internal follow-up.")
        lead = crm.lead(tx, who, run["crm_lead_id"])
        entry = crm.add_followup(tx, who, FollowupInput(title="Review outreach response", kind="Task", due_at=form.due_at),
                                 lead["customer_id"], lead["id"])
        saved = update_run(tx, who, run, crm_followup_id=entry["id"])
        event(tx, who, saved, "Internal review scheduled", evidence={"followup_id": entry["id"]})
        return present(tx, who, saved)

    @api.post(PREFIX + "/runs/{key}/opt-out", tags=["Prospect workflows"])
    def record_opt_out(key: UUID, form: Reason, auth: Auth):
        tx, who = auth
        return opt_out(tx, who, allowed(tx, who, key), form.reason)

    @api.post(PREFIX + "/runs/{key}/reply", tags=["Prospect workflows"])
    def reply(key: UUID, form: Reply, auth: Auth):
        tx, who = auth
        run = allowed(tx, who, key)
        if form.kind in {"Opt out", "Complaint"}:
            if form.kind == "Complaint":
                require_state(run, "Outreach sent", "Follow-up pending")
            return opt_out(tx, who, run, form.evidence_reference, form.kind)
        require_state(run, "Outreach sent", "Follow-up pending")
        if suppression(tx, who, run["recipient"]):
            raise HTTPException(409, "This contact has opted out.")
        if form.kind == run["response_kind"] and form.evidence_reference == run["response_evidence"]:
            return present(tx, who, run)
        followup_id = run["crm_followup_id"]
        if form.kind == "Interested" and run["response_kind"] != "Interested":
            if not form.due_at or form.due_at <= now():
                raise HTTPException(422, "Choose a future due time for the CRM follow-up.")
            lead = crm.lead(tx, who, run["crm_lead_id"])
            close_followup(tx, who, run, "Replaced by meeting follow-up")
            followup = crm.add_followup(tx, who, FollowupInput(
                title="Confirm prospect meeting", kind="Meeting", due_at=form.due_at,
            ), lead["customer_id"], lead["id"])
            followup_id = followup["id"]
        if form.kind == "Not interested":
            close_followup(tx, who, run, "Prospect declined")
        saved = update_run(tx, who, run, response_kind=form.kind, response_evidence=form.evidence_reference,
                           crm_followup_id=followup_id, state="Follow-up pending" if form.kind == "Interested" else "Closed")
        event(tx, who, saved, "Reply classified", form.kind,
              {"reference": form.evidence_reference, "followup_id": followup_id})
        return present(tx, who, saved)

    @api.post(PREFIX + "/runs/{key}/meeting", tags=["Prospect workflows"])
    def meeting(key: UUID, form: Meeting, auth: Auth):
        tx, who = auth
        run = allowed(tx, who, key)
        if run["meeting_id"] and run["state"] == "Meeting scheduled":
            return present(tx, who, run)
        require_state(run, "Follow-up pending")
        if suppression(tx, who, run["recipient"]):
            raise HTTPException(409, "This contact has opted out.")
        if form.starts_at <= now() or not form.join_url:
            raise HTTPException(422, "Choose a future confirmed time and provide the meeting link.")
        scheduled = save_meeting(tx, who, form)
        close_followup(tx, who, run, "Meeting confirmed")
        saved = update_run(tx, who, run, meeting_id=scheduled["id"], state="Meeting scheduled")
        event(tx, who, saved, "Meeting scheduled", evidence={"meeting_id": scheduled["id"], "starts_at": scheduled["starts_at"]})
        return present(tx, who, saved)

    @api.post(PREFIX + "/runs/{key}/pause", tags=["Prospect workflows"])
    def pause(key: UUID, form: Pause, auth: Auth):
        tx, who = auth
        run = allowed(tx, who, key)
        if run["state"] in TERMINAL or suppression(tx, who, run["recipient"]):
            raise HTTPException(409, "A closed or suppressed workflow cannot change its pause state.")
        if bool(run["paused"]) == form.paused:
            return present(tx, who, run)
        saved = update_run(tx, who, run, paused=int(form.paused))
        event(tx, who, saved, "Paused" if form.paused else "Resumed", form.reason)
        return present(tx, who, saved)

    @api.post(PREFIX + "/runs/{key}/cancel", tags=["Prospect workflows"])
    def cancel(key: UUID, form: Reason, auth: Auth):
        tx, who = auth
        run = allowed(tx, who, key)
        if run["state"] == "Cancelled":
            return present(tx, who, run)
        if run["state"] in TERMINAL:
            raise HTTPException(409, "This workflow is already closed.")
        close_followup(tx, who, run, "Prospect workflow cancelled")
        saved = update_run(tx, who, run, state="Cancelled", paused=0, approval_hash=None,
                           approved_by=None, expires_at=None)
        event(tx, who, saved, "Cancelled", form.reason)
        return present(tx, who, saved)
