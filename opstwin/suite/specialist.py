"""Evidence-driven tender, customer success, catalogue and cash workflows."""
import base64
import csv
import io
import json
import os
import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal
from urllib.error import URLError
from urllib.request import Request, build_opener
from uuid import UUID
from zoneinfo import ZoneInfo
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi.responses import Response
from pydantic import AwareDatetime, Field, HttpUrl, StringConstraints, TypeAdapter, ValidationError

from .. import crm, platform
from ..models import FollowupInput, Form, Name, timestamp
from ..security import Identity, SALES_ROLES
from . import cash, documents
from .growth import clean, fail, percent
from .growth_connector import NoRedirect
from .shared import ADMIN, Slice, add, get, notice, rows, update
from .specialist_catalogue import AGENTS

ROOT = "/suite/specialist"
RECORDS = "specialist_records"
EVENTS = "specialist_events"
SOURCES = "specialist_tender_sources"
Kind = Literal["tenders", "success", "products", "cash"]
MANAGERS = ADMIN | {"sales_manager"}
FINANCE = ADMIN | {"finance_user"}
TERMINAL = {"Won", "Lost", "No bid", "Renewed", "Churned", "Retired", "Closed"}
TIME = TypeAdapter(AwareDatetime)
GATES = {
    "Bid approval": MANAGERS, "No bid approval": MANAGERS, "Pricing approval": FINANCE, "Signatory approval": ADMIN,
    "Catalogue approval": MANAGERS, "Period close approval": FINANCE,
}
GATE_STAGE = {"Bid approval": ("tenders", "Bid review"), "No bid approval": ("tenders", "Bid review"), "Pricing approval": ("tenders", "Final review"),
              "Signatory approval": ("tenders", "Final review"), "Catalogue approval": ("products", "Review"),
              "Period close approval": ("cash", "Review")}
EVENT_APPROVALS = {
    "Journal draft": "Journal approval", "Payment run draft": "Payment run approval",
    "Write-off draft": "Write-off approval", "Tax deadline": "Tax filing approval",
}


class SpecialistRecord(Form):
    title: Name
    owner_id: UUID | None = None
    customer_id: UUID | None = None
    data: dict[str, str | int | None]


class SpecialistEdit(Form):
    revision: int = Field(ge=1)
    data: dict[str, str | int | None]


class SpecialistEvent(Form):
    action: Name
    source: Name
    revision: int = Field(ge=1)
    data: dict[str, str | int | None] = Field(default_factory=dict)


class SpecialistStage(Form):
    target: Name
    reason: Name
    revision: int = Field(ge=1)


class SpecialistSource(Form):
    name: Name
    source_url: HttpUrl
    owner_id: UUID
    review_days: Annotated[int, Field(ge=1, le=90)] = 7


class TenderNotice(Form):
    title: Name
    reference: Name
    issued: date
    deadline: AwareDatetime
    text: Annotated[str, StringConstraints(max_length=4000)] = ""


class TenderNoticeBatch(Form):
    notices: Annotated[list[TenderNotice], Field(min_length=1, max_length=50)]


class BankCSV(Form):
    csv_data: Annotated[str, StringConstraints(min_length=1, max_length=30000)]


class SourceCheck(Form):
    evidence: Name


class EventDecision(Form):
    event_id: UUID
    evidence: Name


def allowed(who, kind):
    if kind == "cash":
        return who.role in FINANCE
    if kind == "products":
        return who.can("crm.write") or who.role == "finance_user"
    return who.can("crm.write") or (kind == "tenders" and who.role == "finance_user")


def scope(who, kind):
    crm.require(allowed(who, kind))
    if who.role in MANAGERS or who.role == "finance_user" or kind == "products":
        return "1 = 1", ()
    if kind == "tenders":
        return """(owner_id = ? OR EXISTS (SELECT 1 FROM specialist_section_access a
                  WHERE a.organization_id = specialist_records.organization_id AND a.record_id = specialist_records.id AND a.user_id = ?))""", (who.user_id, who.user_id)
    return "owner_id = ?", (who.user_id,)


def editable(who, item):
    if item["kind"] == "cash":
        return who.role in FINANCE
    if item["kind"] == "products":
        return who.role in MANAGERS
    return who.can("crm.write") and (who.role in MANAGERS or item["owner_id"] == who.user_id)


def open_record(tx, who, kind, key):
    predicate, args = scope(who, kind)
    item = crm.found(tx.one(f"""SELECT * FROM {RECORDS} WHERE organization_id = ? AND kind = ? AND id = ?
                               AND {predicate}""", (who.organization_id, kind, str(key), *args)), "Specialist record")
    item["data"] = json.loads(item["data"])
    return item


def events_for(tx, who, item):
    data = tx.all(f"""SELECT * FROM {EVENTS} WHERE organization_id = ? AND record_id = ?
                      ORDER BY created_at DESC, id DESC""", (who.organization_id, item["id"]))
    for row in data:
        row["data"] = json.loads(row["data"])
    return data


def events_of(events, action):
    return [row for row in events if row["action"] == action]


def keyed(events, action, field):
    current = {}
    for event in reversed(events_of(events, action)):
        current[event["data"][field].casefold()] = event
    return current


def activity(tx, who, item, action, payload, reference=None):
    key = add(tx, who, EVENTS, record_id=item["id"], actor_id=who.user_id, revision=item["revision"],
              action=action, reference=reference, data=json.dumps(payload), created_at=timestamp())
    update(tx, who, RECORDS, item["id"], updated_at=timestamp())
    crm.activity(tx, who, "Specialist · " + action, item["title"], item["customer_id"])
    return key


def changed(item, revision):
    if item["revision"] != revision:
        fail("The record changed. Refresh and try again.", 409)


def active_role(tx, who, actor):
    result = tx.one("SELECT role FROM memberships WHERE organization_id = ? AND user_id = ? AND active = 1",
                    (who.organization_id, actor))
    return result["role"] if result else None


def approvals(tx, who, item, events):
    return {row["action"]: row for row in events if row["action"] in GATES and row["revision"] == item["revision"]
            and row["actor_id"] != item["created_by"] and row["actor_id"] != item["owner_id"] and
            active_role(tx, who, row["actor_id"]) in GATES[row["action"]]}


def need_review(reviews, *names):
    if any(name not in reviews for name in names) or len({reviews[name]["actor_id"] for name in names}) != len(names):
        fail("Independent reviewers must sign off on the current revision.", 409)


def validate(fields, data):
    custom = {"source", "member", "datetime-local"}
    specs = {field.key: field for field in fields if field.type in custom}
    normal = clean([field for field in fields if field.type not in custom], {k: v for k, v in data.items() if k not in specs})
    for key, field in specs.items():
        value = data.get(key)
        if not value:
            if field.required:
                fail(f"{field.label} is required.")
            continue
        try:
            normal[key] = timestamp(TIME.validate_python(value)) if field.type == "datetime-local" else cash.valid_id(value)
        except ValidationError:
            fail(f"Enter a valid value for {field.label}.")
    return normal


def record_data(tx, who, kind, data):
    result = validate(AGENTS[kind]["fields"], data)
    if kind == "tenders":
        get(tx, who, SOURCES, result["source"], "Authorised tender source")
        if result["issued"] > result["deadline"][:10]:
            fail("The issue date must be before the submission deadline.")
    if kind == "cash" and result["start"] > result["end"]:
        fail("The accounting period start must precede its end.")
    return result


def published_catalogue(tx, who, code, currency):
    crm.require(currency == platform.organization(tx, who)["currency"],
                "The record currency must match the current catalogue currency.")
    row = tx.one(f"""SELECT id, stage FROM {RECORDS} WHERE organization_id = ? AND kind = 'products'
                     AND product_code = ? AND currency = ?""", (who.organization_id, code.casefold(), currency))
    if not row or row["stage"] == "Retired":
        fail("Select a published product in this currency.")
    release = tx.one(f"""SELECT data FROM {EVENTS} WHERE organization_id = ? AND record_id = ? AND action = 'Published snapshot'
                         ORDER BY created_at DESC, id DESC LIMIT 1""", (who.organization_id, row["id"]))
    if not release:
        fail("Select a published product in this currency.")
    return json.loads(release["data"])


def next_stages(item):
    stage = item["stage"]
    if stage in TERMINAL:
        return []
    if stage == "Bid review":
        return ["Drafting", "No bid"]
    if stage == "Submitted":
        return ["Won", "Lost"]
    if stage == "Renewal":
        return ["Renewed", "Churned"]
    if stage == "Published":
        return ["Retired"]
    stages = AGENTS[item["kind"]]["stages"]
    return [stages[stages.index(stage) + 1]]


def may_revise(item):
    return item["stage"] in {
        "tenders": {"Intake", "Bid review"},
        "success": {"Handoff", "Onboarding", "Adoption", "Value review", "Renewal", "Renewed"},
        "products": {"Draft", "Review", "Published"}, "cash": {"Open"},
    }[item["kind"]]


def tender_pack(item, events):
    requirements = keyed(events, "Requirement", "clause")
    responses = keyed(events, "Response", "clause")
    checklist = keyed(events, "Checklist", "item")
    lines = events_of(events, "Price line")
    combined = []
    for identifier, event in requirements.items():
        response = responses.get(identifier)
        if response and response["data"]["requirement_id"] != event["id"]:
            response = None
        combined.append({**event["data"], "response": response["data"] if response else None,
                         "source": event["data"].get("source")})
    mandatory = [row for row in combined if row["mandatory"] == "Mandatory"]
    covered = sum(bool(row["response"]) for row in mandatory)
    eligible = sum(row["eligible"] == "Confirmed" for row in mandatory)
    submitted = events_of(events, "Submission receipt")
    return {"matrix": combined, "checklist": list(checklist), "price_minor": sum(row["data"]["total_minor"] for row in lines),
            "price_lines": [row["data"] for row in lines], "mandatory": len(mandatory), "covered": covered,
            "completeness_percent": percent(covered, len(mandatory)), "bid_fit_percent": percent(eligible, len(mandatory)),
            "risk_count": sum(bool(row.get("risk")) or not row["response"] for row in combined),
            "bid_cost_minor": sum(row["data"]["amount"] for row in events_of(events, "Bid cost")),
            "on_time": submitted[0]["data"]["submitted_at"] <= item["data"]["deadline"] if submitted else None}


def success_health(item, events):
    plan = item["data"]
    usage = events_of(events, "Usage")
    support = events_of(events, "Support")
    satisfaction = events_of(events, "Feedback")
    parts = {}
    if usage:
        parts["Adoption against target"] = min(100, round(100 * usage[0]["data"]["adoption"] / plan["target"]))
    if support:
        parts["Unresolved priority issues"] = max(0, 100 - 25 * support[0]["data"]["open"])
    if satisfaction:
        parts["Consented feedback"] = satisfaction[0]["data"]["score"]
    score = round(sum(parts.values()) / len(parts)) if parts else None
    achieved = events_of(events, "Milestone")
    reached = [row for row in achieved if row["data"]["outcome"] == "Value achieved"]
    first = date.fromisoformat(reached[-1]["created_at"][:10]) if reached else None
    return {"health_score": score, "health_inputs": parts, "adoption_percent": usage[0]["data"]["adoption"] if usage else None,
            "satisfaction_percent": satisfaction[0]["data"]["score"] if satisfaction else None,
            "time_to_value_days": (first - date.fromisoformat(item["created_at"][:10])).days if first else None,
            "renewal_forecast_minor": plan.get("forecast"),
            "renewed_value_minor": next((row["data"]["amount"] for row in events if row["action"] == "Renewal outcome"), None),
            "expansion_won_minor": sum(row["data"]["value"] for row in keyed(events, "Expansion", "description").values()
                                       if row["data"]["status"] == "Won")}


def product_metrics(item, events):
    samples = [row["data"] for row in events_of(events, "Usage and margin")]
    sums = {field: sum(row[field] for row in samples) for field in ("users", "adopted", "features", "eligible", "attached",
                                                                  "units", "revenue", "baseline", "cost_total")}
    return {"need_clusters": dict(Counter(row["data"]["category"] for row in events_of(events, "Product signal"))),
            "adoption_percent": percent(sums["adopted"], sums["users"]),
            "feature_usage_percent": percent(sums["features"], sums["adopted"]),
            "attach_rate_percent": percent(sums["attached"], sums["eligible"]),
            "price_realisation_percent": percent(sums["revenue"], sums["baseline"]),
            "margin_percent": percent(sums["revenue"] - sums["cost_total"], sums["revenue"])}


def extract_requirements(source):
    if not source:
        return []
    candidates = [line.strip()[:500] for line in source.splitlines()
                  if re.search(r"\b(must|shall|required|mandatory|eligibility|deadline)\b", line, re.IGNORECASE)]
    return list(dict.fromkeys(candidates))[:50]


def tender_event(tx, who, item, events, form, result):
    action, state = form.action, item["stage"]
    if action == "Submission receipt":
        sign = approvals(tx, who, item, events)
        need_review(sign, "Pricing approval", "Signatory approval")
        crm.require(state == "Ready" and who.user_id == sign["Signatory approval"]["actor_id"],
                    "The approved signatory must record submission evidence.")
        if result["submitted_at"] > timestamp() or result["submitted_at"][:10] < item["data"]["issued"]:
            fail("Record a valid actual submission time.")
        if events_of(events, action):
            fail("Submission has already been recorded.", 409)
        return
    if action == "Requirement":
        if state not in {"Intake", "Bid review", "Drafting"}:
            fail("Requirements can be edited before final review.", 409)
        crm.member_for(tx, who, result["assignee"], SALES_ROLES)
        tx.execute("""INSERT INTO specialist_section_access VALUES (?, ?, ?)
                      ON CONFLICT (organization_id, record_id, user_id) DO NOTHING""",
                   (who.organization_id, item["id"], result["assignee"]))
        notice(tx, who, result["assignee"], "Tender section assigned", item["title"], f"specialist?tab=tenders&record={item['id']}")
    elif action in {"Response", "Price line", "Checklist"} and state != "Drafting":
        fail("Draft responses, prices and checks during Drafting.", 409)
    if action == "Response":
        clause = keyed(events, "Requirement", "clause").get(result["clause"].casefold())
        if not clause:
            fail("Add the clause to the compliance matrix first.")
        crm.require(who.role in MANAGERS or who.user_id == clause["data"]["assignee"],
                    "Only the assigned section owner or a manager can save a response.")
        result["document"] = cash.valid_id(result["document"])
        document, version = documents.version(tx, who, result["document"], result["version"])
        crm.require(documents.may_read_version(tx, who, document, version))
        if version["status"] != "Approved":
            fail("Choose an approved evidence version.")
        result.update(requirement_id=clause["id"], filename=version["filename"])
    if action == "Price line":
        release = published_catalogue(tx, who, result["code"], item["currency"])
        if result["quantity"] <= 0:
            fail("Enter a positive quantity.")
        result.update(unit_price_minor=release["price"], total_minor=release["price"] * result["quantity"],
                      catalogue_revision=release["revision"])


def success_event(tx, who, item, events, form, result):
    action = form.action
    if action == "Business review":
        if result["starts"] <= timestamp():
            fail("Select a future time for the review.")
        customer = crm.customer(tx, who, item["customer_id"])
        followup = crm.add_followup(tx, who, FollowupInput(title="Customer business review", kind="Meeting",
                                    due_at=datetime.fromisoformat(result["starts"])), customer["id"])
        result["followup_id"] = followup["id"]
    if action == "Milestone" and result["outcome"] == "Planned":
        notice(tx, who, item["owner_id"], "Customer milestone planned", result["milestone"],
               f"specialist?tab=success&record={item['id']}")
    if action in {"Usage", "Feedback", "Support"}:
        previous = success_health(item, events)["health_score"]
        health = success_health(item, [{"action": action, "data": result}, *events])["health_score"]
        if health < 65 and (previous is None or previous >= 65):
            notice(tx, who, item["owner_id"], "Customer health risk", item["title"],
                   f"specialist?tab=success&record={item['id']}")
    if action == "Renewal outcome" and item["stage"] != "Renewal":
        fail("Capture the confirmed value during Renewal.")


def product_event(tx, who, item, events, form, result):
    if form.action not in {"Usage and margin", "Simulation", "Offer draft"}:
        return
    data = item["data"]
    action = form.action
    if action != "Simulation":
        data = published_catalogue(tx, who, data["sku"], item["currency"])
    if action == "Usage and margin":
        if result["features"] > result["adopted"] or result["adopted"] > result["users"] or result["attached"] > result["eligible"]:
            fail("Adoption, feature and attach counts must fit their denominators.")
        result.update(baseline=result["units"] * data["price"], cost_total=result["units"] * data["cost"])
    if action == "Simulation":
        result.update(revenue_minor=result["price"] * result["units"], cost_minor=data["cost"] * result["units"],
                      delta_minor=(result["price"] - data["price"]) * result["units"])
        result["margin_percent"] = percent(result["revenue_minor"] - result["cost_minor"], result["revenue_minor"])
    if action == "Offer draft":
        if result["units"] <= 0:
            fail("Enter a positive quantity.")
        unit = (data["price"] * (100 - result["discount"]) + 50) // 100
        result.update(unit_price_minor=unit, total_minor=unit * result["units"],
                      exception=result["discount"] > data["discount"], catalogue_revision=data["revision"])


def cash_event(finance, tx, who, item, events, form, result):
    action = form.action
    if action in {"Bank line", "Cash forecast line"}:
        if not cash.period(item, result["date"]) or result["amount"] <= 0:
            fail("Provide a positive amount within the accounting period.")
    elif action == "Invoice intake":
        cash.invoice_intake(finance, tx, who, item, result)
        if any(row["data"]["bill"] == result["bill"] for row in events_of(events, action)):
            fail("This bill is already in this period.", 409)
    elif action == "Payment run draft":
        cash.payment_draft(finance, tx, who, item, result)
    elif action == "Reconcile":
        cash.reconcile(finance, tx, who, item, result, events)
    elif action == "Bank exception":
        bank = next((row for row in events_of(events, "Bank line") if row["reference"] == result["bank"]), None)
        if not bank:
            fail("Select an existing bank statement reference.")
        crm.require(bank["actor_id"] != who.user_id, "An independent reviewer must record a bank exception disposition.")
        if any(row["data"]["bank"] == result["bank"] for row in events
               if row["action"] in {"Bank exception", "Reconcile"}):
            fail("This bank line already has a disposition.", 409)
    elif action == "Exception resolved":
        exception = next((row for row in events_of(events, "Invoice intake")
                          if row["id"] == result["event"] and not row["data"]["matched"]), None)
        if not exception:
            fail("Select an existing intake exception.")
        crm.require(exception["actor_id"] != who.user_id, "A second reviewer must resolve invoice exceptions.")


def stage_checks(tx, who, item, events, target):
    kind, data = item["kind"], item["data"]
    reviews = approvals(tx, who, item, events)
    if kind == "tenders":
        pack = tender_pack(item, events)
        if target == "Bid review" and (not pack["mandatory"] or not all(data.get(key) for key in ("eligibility", "strategy", "authority"))):
            fail("Record mandatory eligibility, bid rationale and the signatory authority before review.")
        if target == "No bid":
            need_review(reviews, "No bid approval")
        if target == "Drafting":
            need_review(reviews, "Bid approval")
            if pack["bid_fit_percent"] != 100:
                fail("Resolve all mandatory eligibility gaps before bidding.")
            if data["deadline"] <= timestamp():
                fail("This submission deadline has passed.", 409)
        if target == "Final review" and (not pack["mandatory"] or pack["mandatory"] != pack["covered"] or
                                         pack["bid_fit_percent"] != 100 or not pack["price_lines"] or len(pack["checklist"]) != 4):
            fail("Complete mandatory responses, controlled pricing and all four submission checks.")
        if target == "Ready" and data["deadline"] <= timestamp():
            fail("The tender deadline has passed. Review with the authorised signatory.", 409)
        if target in {"Ready", "Submitted"}:
            need_review(reviews, "Pricing approval", "Signatory approval")
        if target == "Submitted" and not events_of(events, "Submission receipt"):
            fail("The authorised signatory must record the submission receipt.")
    elif kind == "success":
        requirements = {"Adoption": "Milestone", "Value review": "Usage", "Renewed": "Renewal outcome"}
        if target == "Adoption" and not any(row["data"]["outcome"] != "Planned" for row in events_of(events, "Milestone")):
            fail("Complete at least one onboarding milestone.")
        if target in requirements and not events_of(events, requirements[target]):
            fail("Record the evidence required for this customer success stage.")
        if target == "Renewal" and not data.get("proposal"):
            fail("Draft the renewal proposal before review.")
    elif kind == "products":
        if target == "Published":
            if platform.organization(tx, who)["currency"] != item["currency"]:
                fail("The price currency must match the current workspace currency.")
            if data["cost"] > data["price"]:
                fail("Resolve the catalogue inconsistency: list price is below unit cost.")
            need_review(reviews, "Catalogue approval", "Pricing approval")
    elif target == "Closed":
        if data["end"] > local_date(tx, who):
            fail("The accounting period has not ended.", 409)
        need_review(reviews, "Period close approval")
        checks = {row["data"]["check"] for row in events_of(events, "Close check") if row["revision"] == item["revision"]}
        if len(checks) != 4 or cash.metrics(item, events)["open_exceptions"]:
            fail("Complete all close checkpoints and resolve invoice exceptions.")
        reconciled = {row["data"]["bank"] for row in events if row["action"] in {"Reconcile", "Bank exception"}}
        if any(row["reference"] not in reconciled for row in events_of(events, "Bank line")):
            fail("Reconcile all statement lines or record independent exception dispositions.")
        journals = {row["data"]["event_id"] for row in events_of(events, "Journal posted")}
        if any(row["id"] not in journals for row in events_of(events, "Journal draft")):
            fail("Post all reviewed draft journals before closing.")


def local_date(tx, who):
    return datetime.now(ZoneInfo(platform.organization(tx, who)["timezone"])).date().isoformat()


def author_events(kind):
    return {"tenders": tender_event, "success": success_event, "products": product_event}[kind]


def format_record(tx, who, item, events):
    kind = item["kind"]
    reviews = approvals(tx, who, item, events)
    if kind == "tenders":
        pack = tender_pack(item, events)
        metrics = {key: value for key, value in pack.items() if key not in {"matrix", "price_lines", "checklist"}}
    elif kind == "success":
        pack = {"recommendation": "Review training, support and renewal plan" if
                (success_health(item, events)["health_score"] or 0) < 65 else "Review value evidence and validate expansion fit"}
        metrics = success_health(item, events)
        metrics["days_to_renewal"] = (date.fromisoformat(item["data"]["renewal"]) - date.fromisoformat(local_date(tx, who))).days
    elif kind == "products":
        pack = {"inconsistencies": ["List price is below cost"] if item["data"]["cost"] > item["data"]["price"] else []}
        metrics = product_metrics(item, events)
    else:
        today = local_date(tx, who)
        milestones = events_of(events, "Tax deadline")
        due = [row for row in milestones if row["data"]["due"] <= today and not event_decision(tx, who, row, events)]
        pack = {"tax_deadlines_due_or_overdue": [row["data"] for row in due]}
        metrics = cash.metrics(item, events)
        metrics["tax_reviews_due"] = len(due)
    return {**item, "metrics": metrics, "pack": pack, "can_edit": editable(who, item), "can_revise": may_revise(item),
            "can_respond": kind == "tenders" and who.can("crm.write") and item["stage"] == "Drafting",
            "targets": next_stages(item), "approvals": list(reviews),
            "available_approvals": [name for name in GATES if gate_stage(name, item) and name not in reviews
                                    and who.role in GATES[name] and who.user_id not in {item["created_by"], item["owner_id"]}],
            "can_receipt": kind == "tenders" and item["stage"] == "Ready" and
                           reviews.get("Signatory approval", {}).get("actor_id") == who.user_id,
            "can_finance_review": kind in {"products", "cash"} and who.role in FINANCE}


def gate_stage(action, item):
    if action == "Pricing approval" and item["kind"] == "products":
        return item["stage"] == "Review"
    return (item["kind"], item["stage"]) == GATE_STAGE[action]


def special_record_options(tx, who, kind):
    if kind == "tenders":
        return rows(tx, who, SOURCES, columns="id,name,source_url,last_checked_at,review_days,owner_id", limit=100, order="name")["items"]
    return []


def review_source(tx, who, key):
    source = get(tx, who, SOURCES, key, "Tender source")
    crm.require(who.role in MANAGERS or (who.can("crm.write") and who.user_id == source["owner_id"]))
    return source


def feed_enabled(who, source):
    urls = {value.strip() for value in os.getenv("OPSTWIN_TENDER_FEED_URLS", "").splitlines() if value.strip()}
    return os.getenv("OPSTWIN_TENDER_FEED_WORKSPACE_ID") == who.organization_id and source["source_url"] in urls


def load_notice_feed(who, source):
    if not feed_enabled(who, source):
        fail("This source is not configured as an approved machine-readable feed.", 409)
    try:
        request = Request(source["source_url"], headers={"Accept": "application/json"})
        with build_opener(NoRedirect()).open(request, timeout=5) as reply:
            contents = reply.read(50001)
        if len(contents) > 50000:
            fail("The approved feed response was too large.", 502)
        return TenderNoticeBatch.model_validate_json(contents)
    except (ValidationError, URLError, OSError):
        fail("The approved feed could not be loaded using the configured JSON format.", 502)


def ingest_notices(tx, who, source, batch):
    crm.member_for(tx, who, source["owner_id"], SALES_ROLES)
    created = []
    skipped = 0
    stamp = timestamp()
    currency = platform.organization(tx, who)["currency"]
    for notice_record in batch.notices:
        code = notice_record.reference.casefold()
        existing = tx.one(f"""SELECT id FROM {RECORDS} WHERE organization_id = ? AND kind = 'tenders'
                               AND product_code = ?""", (who.organization_id, code))
        if existing:
            skipped += 1
            continue
        data = {"reference": notice_record.reference, "source": source["id"], "issued": notice_record.issued.isoformat(),
                "deadline": timestamp(notice_record.deadline), "text": notice_record.text,
                "eligibility": "", "strategy": "", "authority": ""}
        if data["issued"] > data["deadline"][:10]:
            fail("The feed has a notice with an issue date after its deadline.")
        key = add(tx, who, RECORDS, kind="tenders", title=notice_record.title, owner_id=source["owner_id"],
                  created_by=who.user_id, product_code=code, stage="Intake", revision=1, currency=currency,
                  data=json.dumps(data), created_at=stamp, updated_at=stamp)
        activity(tx, who, {"id": key, "revision": 1, "title": notice_record.title, "customer_id": None},
                 "Tender notice ingested", {"source": source["name"]})
        notice(tx, who, source["owner_id"], "Tender opportunity discovered", notice_record.title,
               f"specialist?tab=tenders&record={key}")
        created.append(key)
    update(tx, who, SOURCES, source["id"], last_checked_at=stamp)
    return {"created": created, "duplicates": skipped}


def mount(api, Auth, finance):
    tags = ["Specialist agents"]

    @api.get(ROOT + "/catalogue", tags=tags)
    def catalogue(auth: Auth):
        _, who = auth
        read = {key: entry for key, entry in AGENTS.items() if allowed(who, key)}
        crm.require(bool(read))
        return read

    @api.get(ROOT + "/tender-sources", tags=tags)
    def sources(auth: Auth):
        tx, who = auth
        crm.require(allowed(who, "tenders"))
        now = datetime.now(timezone.utc)
        return [dict(row, feed_enabled=feed_enabled(who, row), due=not row["last_checked_at"] or
                      now >= datetime.fromisoformat(row["last_checked_at"]) + timedelta(days=row["review_days"]))
                for row in special_record_options(tx, who, "tenders")]

    @api.post(ROOT + "/tender-sources", tags=tags, status_code=201)
    def add_source(form: SpecialistSource, auth: Auth):
        tx, who = auth
        crm.require(who.role in MANAGERS)
        if form.source_url.scheme != "https" or form.source_url.username or form.source_url.password:
            fail("Register an HTTPS authority URL without credentials.")
        crm.member_for(tx, who, form.owner_id, SALES_ROLES)
        key = add(tx, who, SOURCES, name=form.name, source_url=str(form.source_url), owner_id=str(form.owner_id),
                  review_days=form.review_days, created_at=timestamp())
        crm.activity(tx, who, "Tender source authorised", form.name)
        return {"id": key}

    @api.post(ROOT + "/tender-sources/{key}/checked", tags=tags)
    def checked(key: UUID, form: SourceCheck, auth: Auth):
        tx, who = auth
        source = review_source(tx, who, key)
        update(tx, who, SOURCES, key, last_checked_at=timestamp())
        crm.activity(tx, who, "Tender source checked", source["name"] + " · " + form.evidence)
        return {"id": str(key)}

    @api.post(ROOT + "/tender-sources/{key}/import", status_code=201, tags=tags)
    def import_notices(key: UUID, form: TenderNoticeBatch, auth: Auth):
        tx, who = auth
        return ingest_notices(tx, who, review_source(tx, who, key), form)

    @api.post(ROOT + "/tender-sources/{key}/sync", tags=tags)
    def sync_notices(key: UUID, auth: Auth):
        tx, who = auth
        source = review_source(tx, who, key)
        return ingest_notices(tx, who, source, load_notice_feed(who, source))

    @api.get(ROOT + "/cash/ageing", tags=tags)
    def ageing(auth: Auth):
        tx, who = auth
        crm.require(who.role in FINANCE)
        return cash.request(finance, tx, who, "finance/ledger/operations")

    @api.get(ROOT + "/{kind}", tags=tags)
    def index(kind: Kind, auth: Auth, offset: Slice = 0):
        tx, who = auth
        predicate, args = scope(who, kind)
        where = f"kind = ? AND ({predicate})"
        page = rows(tx, who, RECORDS, columns="id,title,stage,updated_at,customer_id,owner_id", where=where,
                    params=(kind, *args), order="updated_at DESC,id", offset=offset, limit=25)
        counts = tx.all(f"""SELECT stage,COUNT(*) AS n FROM {RECORDS} WHERE organization_id = ? AND {where}
                            GROUP BY stage""", (who.organization_id, kind, *args))
        page["stages"] = {row["stage"]: row["n"] for row in counts}
        won = page["stages"].get("Won", 0)
        renewed = page["stages"].get("Renewed", 0)
        if kind == "tenders":
            page["metrics"] = {"win_rate_percent": percent(won, won + page["stages"].get("Lost", 0))}
            receipts = tx.all(f"""SELECT e.data AS receipt,r.data AS tender FROM {EVENTS} e JOIN {RECORDS} r
                                   ON r.id = e.record_id AND r.organization_id = e.organization_id
                                   WHERE r.organization_id = ? AND e.action = 'Submission receipt'
                                   AND r.id IN (SELECT id FROM {RECORDS} WHERE organization_id = ? AND {where})""",
                              (who.organization_id, who.organization_id, kind, *args))
            page["metrics"]["on_time_percent"] = percent(sum(json.loads(row["receipt"])["submitted_at"] <=
                                                               json.loads(row["tender"])["deadline"] for row in receipts), len(receipts))
        if kind == "success":
            closed = renewed + page["stages"].get("Churned", 0)
            page["metrics"] = {"renewal_percent": percent(renewed, closed), "churn_percent": percent(closed - renewed, closed)}
        return page

    @api.post(ROOT + "/{kind}", tags=tags, status_code=201)
    def create(kind: Kind, form: SpecialistRecord, auth: Auth):
        tx, who = auth
        crm.require(editable(who, {"kind": kind, "owner_id": who.user_id}))
        owner = str(form.owner_id or who.user_id)
        crm.require(owner == who.user_id or who.role in MANAGERS)
        crm.member_for(tx, who, owner, FINANCE if kind == "cash" else SALES_ROLES)
        if (kind == "success") != bool(form.customer_id):
            fail("Customer success plans require an existing CRM account.")
        customer = crm.customer(tx, who, form.customer_id)["id"] if form.customer_id else None
        if customer and owner != who.user_id:
            crm.customer(tx, Identity(owner, who.organization_id, active_role(tx, who, owner)), customer)
        data = record_data(tx, who, kind, form.data)
        if kind == "cash" and any(
            prior["start"] <= data["end"] and data["start"] <= prior["end"]
            for prior in (json.loads(row["data"]) for row in tx.all(
                f"SELECT data FROM {RECORDS} WHERE organization_id = ? AND kind = 'cash' AND currency = ?",
                (who.organization_id, platform.organization(tx, who)["currency"])))
        ):
            fail("An accounting period in this currency overlaps these dates.", 409)
        if kind == "success" and data["target"] <= 0:
            fail("Set a positive adoption target.")
        key_value = {"tenders": "reference", "products": "sku"}.get(kind)
        code = data[key_value].casefold() if key_value else None
        stamp = timestamp()
        key = add(tx, who, RECORDS, kind=kind, title=form.title, owner_id=owner, created_by=who.user_id,
                  customer_id=customer, product_code=code, stage=AGENTS[kind]["stages"][0], revision=1,
                  currency=platform.organization(tx, who)["currency"], data=json.dumps(data), created_at=stamp, updated_at=stamp)
        item = open_record(tx, who, kind, key)
        activity(tx, who, item, "Created", {})
        if kind == "tenders":
            notice(tx, who, owner, "Tender opportunity recorded", item["title"], f"specialist?tab=tenders&record={key}")
        return {"id": key}

    @api.get(ROOT + "/{kind}/{key}", tags=tags)
    def detail(kind: Kind, key: UUID, auth: Auth, offset: Slice = 0):
        tx, who = auth
        item = open_record(tx, who, kind, key)
        history = events_for(tx, who, item)
        formatted = format_record(tx, who, item, history)
        formatted["history"] = {"items": history[offset:offset + 25], "total": len(history), "offset": offset, "limit": 25}
        if kind == "cash":
            formatted["actions_pending_review"] = [row for row in history if row["action"] in EVENT_APPROVALS
                                                  and not event_decision(tx, who, row, history)]
            formatted["journals_ready"] = [row for row in history if row["action"] == "Journal draft"
                                           and event_decision(tx, who, row, history)
                                           and not any(post["data"]["event_id"] == row["id"] for post in events_of(history, "Journal posted"))]
        if kind == "products":
            formatted["offer_exceptions"] = [row for row in events_of(history, "Offer draft") if row["data"]["exception"] and
                                             not any(approved["data"]["event_id"] == row["id"] for approved in
                                                     events_of(history, "Discount approval"))]
        return formatted

    @api.get(ROOT + "/{kind}/{key}/pack", tags=tags)
    def pack(kind: Kind, key: UUID, auth: Auth):
        tx, who = auth
        item = open_record(tx, who, kind, key)
        history = events_for(tx, who, item)
        report = format_record(tx, who, item, history)
        excerpts = {"success": {"Usage", "Support", "Business review", "Milestone", "Feedback", "Expansion"},
                    "products": {"Product signal", "Published snapshot", "Simulation", "Offer draft", "Discount approval"},
                    "cash": {"Close check", "Tax deadline", "Invoice intake", "Reconcile", "Journal posted", "Cash forecast line"},
                    "tenders": set()}
        return {"title": item["title"], "stage": item["stage"], "revision": item["revision"], "currency": item["currency"],
                "plan": item["data"], "metrics": report["metrics"], "pack": report["pack"],
                "approvals": [{**review["data"], "action": name} for name, review in approvals(tx, who, item, history).items()],
                "evidence": [row for row in history if row["action"] in excerpts[kind] or row["action"].endswith("approval")],
                "requirement_candidates": extract_requirements(item["data"].get("text")) if kind == "tenders" else []}

    @api.get(ROOT + "/tenders/{key}/bundle", tags=tags)
    def tender_bundle(key: UUID, auth: Auth):
        tx, who = auth
        item = open_record(tx, who, "tenders", key)
        if item["stage"] not in {"Ready", "Submitted", "Won", "Lost"}:
            fail("The final submission pack is available after both reviews.", 409)
        history = events_for(tx, who, item)
        if item["stage"] == "Ready":
            need_review(approvals(tx, who, item, history), "Pricing approval", "Signatory approval")
        matrix = tender_pack(item, history)
        buffer = io.BytesIO()
        seen = set()
        total = 0
        with ZipFile(buffer, "w", ZIP_DEFLATED) as output:
            for row in matrix["matrix"]:
                draft = row["response"]
                if not draft:
                    continue
                marker = draft["document"], draft["version"]
                if marker in seen:
                    continue
                doc, version = documents.version(tx, who, *marker)
                crm.require(documents.may_read_version(tx, who, doc, version), "Ask the document owner to share the annexure.")
                if version["status"] != "Approved":
                    fail("The pack contains an annexure without approval.", 409)
                total += version["size_bytes"]
                if total > 10 * 1024 * 1024:
                    fail("The annexures exceed 10 MiB. Download each version from Documents.", 413)
                output.writestr(f"annexures/{doc['id']}-v{version['version']}-{version['filename']}",
                                base64.b64decode(version["content_base64"], validate=True))
                seen.add(marker)
            output.writestr("submission-pack.json", json.dumps({
                "title": item["title"], "revision": item["revision"], "currency": item["currency"], "bid": item["data"],
                **matrix, "reviews": [row["data"] for row in history if row["action"] in GATES and
                                      row["revision"] == item["revision"]],
            }, indent=2, ensure_ascii=False))
        return Response(buffer.getvalue(), media_type="application/zip",
                        headers={"Content-Disposition": 'attachment; filename="opstwin-tender-pack.zip"'})

    @api.put(ROOT + "/{kind}/{key}", tags=tags)
    def revise(kind: Kind, key: UUID, form: SpecialistEdit, auth: Auth):
        tx, who = auth
        item = open_record(tx, who, kind, key)
        crm.require(editable(who, item))
        changed(item, form.revision)
        if not may_revise(item):
            fail("This stage is locked.", 409)
        data = record_data(tx, who, kind, form.data)
        if kind == "success" and data["target"] <= 0:
            fail("Set a positive adoption target.")
        fixed = {"tenders": ("reference", "source", "issued", "deadline"), "products": ("sku",),
                 "cash": ("start", "end"), "success": ("contract",)}[kind]
        if any(data[field] != item["data"][field] for field in fixed):
            fail("The record's identifying fields and dates are fixed. Create a new record for a different scope.")
        item["revision"] += 1
        stage = "Draft" if item["stage"] == "Published" else item["stage"]
        update(tx, who, RECORDS, key, data=json.dumps(data), revision=item["revision"], stage=stage)
        activity(tx, who, item, "Plan revised", {})
        return {"revision": item["revision"]}

    @api.post(ROOT + "/{kind}/{key}/log", tags=tags, status_code=201)
    def log(kind: Kind, key: UUID, form: SpecialistEvent, auth: Auth):
        tx, who = auth
        item = open_record(tx, who, kind, key)
        changed(item, form.revision)
        history = events_for(tx, who, item)
        if len(history) >= 500:
            fail("This record reached its evidence limit.", 409)
        action = form.action
        if action in GATES:
            crm.require(who.role in GATES[action] and who.user_id not in {item["created_by"], item["owner_id"]})
            reviews = approvals(tx, who, item, history)
            simultaneous = {"Pricing approval", "Signatory approval", "Catalogue approval"}
            conflicting_bid = {"Bid approval": "No bid approval", "No bid approval": "Bid approval"}
            conflict = conflicting_bid.get(action) in reviews or (action in simultaneous and
                any(review["actor_id"] == who.user_id and name in simultaneous for name, review in reviews.items()))
            if not gate_stage(action, item) or action in reviews or conflict:
                fail("This revision requires a different reviewer or review stage.", 409)
            if form.data:
                fail("Record only the sign-off evidence reference.")
            if action == "Signatory approval":
                for row in tender_pack(item, history)["matrix"]:
                    annexure = row["response"]
                    if annexure:
                        doc, version = documents.version(tx, who, annexure["document"], annexure["version"])
                        crm.require(documents.may_read_version(tx, who, doc, version), "The signatory needs access to every annexure.")
                        if version["status"] != "Approved":
                            fail("The submission contains an unapproved annexure.", 409)
            stamp = source_review(tx, who, item, action, form.source)
            return {"id": stamp}
        if kind == "tenders":
            crm.require((action == "Submission receipt" and who.role in ADMIN) or
                        (action == "Response" and who.can("crm.write")) or editable(who, item))
        elif kind == "products" and action in {"Product signal", "Offer draft", "Simulation"}:
            crm.require(who.can("crm.write"))
        else:
            crm.require(editable(who, item))
        if item["stage"] in TERMINAL and not (kind == "success" and item["stage"] == "Renewed" and
                                              action in {"Feedback", "Expansion", "Referral", "Usage", "Support"}):
            fail("The record is closed.", 409)
        if kind == "cash" and item["stage"] != "Open":
            fail("Evidence is locked for period review.", 409)
        fields = AGENTS[kind]["actions"].get(action)
        if fields is None or action == "Discount approval":
            fail("Choose a supported evidence action.")
        result = validate(fields, form.data)
        if kind == "cash":
            cash_event(finance, tx, who, item, history, form, result)
        else:
            author_events(kind)(tx, who, item, history, form, result)
        if kind == "tenders" and item["stage"] == "Bid review" and action == "Requirement":
            item["revision"] += 1
            update(tx, who, RECORDS, key, revision=item["revision"])
        key_field = {"Requirement": "clause", "Response": "clause", "Checklist": "item"}.get(action)
        # A clause can cite a revision of the same source. Protect monetary samples from duplicate entries.
        reference = None if key_field else form.source
        return {"id": activity(tx, who, item, action, {**result, "source": form.source}, reference)}

    @api.post(ROOT + "/{kind}/{key}/advance", tags=tags)
    def advance(kind: Kind, key: UUID, form: SpecialistStage, auth: Auth):
        tx, who = auth
        item = open_record(tx, who, kind, key)
        crm.require(editable(who, item))
        changed(item, form.revision)
        history = events_for(tx, who, item)
        if form.target not in next_stages(item):
            fail("This stage transition is unavailable.", 409)
        stage_checks(tx, who, item, history, form.target)
        if kind == "products" and form.target == "Published":
            activity(tx, who, item, "Published snapshot", {**item["data"], "revision": item["revision"]})
        update(tx, who, RECORDS, key, stage=form.target)
        activity(tx, who, item, "Stage · " + form.target, {"source": form.reason})
        return {"stage": form.target}

    @api.post(ROOT + "/cash/{key}/bank-import", tags=tags)
    def import_bank(key: UUID, form: BankCSV, auth: Auth):
        tx, who = auth
        item = open_record(tx, who, "cash", key)
        if item["stage"] != "Open":
            fail("Import statements during the open period.", 409)
        try:
            reader = csv.DictReader(io.StringIO(form.csv_data.lstrip("\ufeff"), newline=""), strict=True)
            if reader.fieldnames != ["reference", "date", "amount", "direction"]:
                fail("Use reference,date,amount,direction as the CSV header.")
            entries = list(reader)
        except csv.Error:
            fail("Use a valid CSV document.")
        history = events_for(tx, who, item)
        if not 1 <= len(entries) <= 50 or len(history) + len(entries) > 500:
            fail("Import 1–50 bank lines in an open period with room for more entries.")
        previous = {row["reference"]: row["data"] for row in events_of(history, "Bank line")}
        accepted = 0
        duplicate = 0
        specs = AGENTS["cash"]["actions"]["Bank line"]
        for entry in entries:
            if None in entry or None in entry.values():
                fail("Every bank line must contain exactly four columns.")
            reference = clean_reference(entry.pop("reference"))
            data = validate(specs, entry)
            if not cash.period(item, data["date"]) or data["amount"] <= 0:
                fail("Bank lines require a valid accounting period date and positive amount.")
            data["source"] = reference
            if reference in previous:
                if previous[reference] != data:
                    fail("Bank reference already exists with different data.", 409)
                duplicate += 1
                continue
            activity(tx, who, item, "Bank line", data, reference)
            previous[reference] = data
            accepted += 1
        return {"accepted": accepted, "duplicate": duplicate}

    @api.post(ROOT + "/cash/{key}/journals", tags=tags, status_code=201)
    def draft_journal(key: UUID, form: cash.DraftJournal, auth: Auth):
        tx, who = auth
        item = open_record(tx, who, "cash", key)
        if item["stage"] != "Open":
            fail("Draft journals during the open period.", 409)
        payload = cash.journal_payload(tx, who, item, form, finance)
        return {"id": activity(tx, who, item, "Journal draft", {**payload, "source": form.reference}, form.reference)}

    @api.post(ROOT + "/{kind}/{key}/event-approval", tags=tags)
    def approve_event(kind: Kind, key: UUID, form: EventDecision, auth: Auth):
        tx, who = auth
        crm.require(who.role in FINANCE)
        item = open_record(tx, who, kind, key)
        history = events_for(tx, who, item)
        event = find_event(history, form.event_id)
        crm.require(event["actor_id"] != who.user_id, "The preparer cannot approve their own work.")
        if kind == "cash" and item["stage"] in {"Open", "Review"}:
            action = EVENT_APPROVALS.get(event["action"])
        elif kind == "products" and item["stage"] != "Retired" and event["action"] == "Offer draft" and event["data"]["exception"]:
            release = published_catalogue(tx, who, item["data"]["sku"], item["currency"])
            if release["revision"] != event["data"]["catalogue_revision"]:
                fail("Recalculate the offer against the current published price.", 409)
            action = "Discount approval"
        else:
            action = None
        if not action:
            fail("This entry is not awaiting approval.")
        prior = event_decision(tx, who, event, history, action)
        if prior:
            return {"id": prior["id"]}
        return {"id": activity(tx, who, item, action, {"event_id": event["id"], "source": form.evidence},
                               event["id"] + ":" + who.user_id)}

    @api.post(ROOT + "/cash/{key}/post-journal", tags=tags)
    def post(key: UUID, form: EventDecision, auth: Auth):
        tx, who = auth
        item = open_record(tx, who, "cash", key)
        history = events_for(tx, who, item)
        event = find_event(history, form.event_id)
        if event["action"] != "Journal draft":
            fail("Select an approved journal draft.")
        prior = next((row for row in events_of(history, "Journal posted") if row["data"]["event_id"] == event["id"]), None)
        if prior:
            return {"journal_id": prior["data"]["journal_id"]}
        if item["stage"] not in {"Open", "Review"}:
            fail("The period is closed.", 409)
        decision = event_decision(tx, who, event, history)
        crm.require(bool(decision) and who.user_id == decision["actor_id"], "Only the independent Finance approver may post this journal.")
        saved = cash.post_journal(finance, tx, who, item, event)
        activity(tx, who, item, "Journal posted", {"event_id": event["id"], "journal_id": saved["id"], "source": form.evidence},
                 event["id"])
        return {"journal_id": saved["id"]}


def source_review(tx, who, item, action, source):
    return activity(tx, who, item, action, {"source": source, "actor": who.user_id},
                    f"{item['revision']}:{who.user_id}")


def clean_reference(value):
    try:
        return TypeAdapter(Name).validate_python(value)
    except ValidationError:
        fail("Each bank reference is required and must be 120 characters or fewer.")


def find_event(history, key):
    return crm.found(next((row for row in history if row["id"] == str(key)), None), "Evidence entry")


def event_decision(tx, who, event, history, action=None):
    name = action or EVENT_APPROVALS.get(event["action"])
    return next((row for row in history if row["action"] == name and row["data"]["event_id"] == event["id"]
                 and row["actor_id"] != event["actor_id"] and active_role(tx, who, row["actor_id"]) in FINANCE), None)
