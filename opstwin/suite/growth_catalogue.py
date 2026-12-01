"""Validated fields and workflow stages for the revenue agents."""
from dataclasses import dataclass

from pydantic import TypeAdapter

from ..models import Name, Notes
from .shared import Money


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    type: str = "notes"
    required: bool = True
    options: tuple[str, ...] = ()


F = Field
FIELD_TYPES = {"text": TypeAdapter(Name), "notes": TypeAdapter(Notes), "money": TypeAdapter(Money)}
AGENTS = {
    "accounts": {
        "name": "Account-Based Marketing & Relationship Mapping",
        "stages": ("Research", "Planned", "Engaging", "Reviewed"),
        "fields": (
            F("units", "Business units and public research"),
            F("priorities", "Priorities and use-case hypotheses"),
            F("plan", "Account strategy and coordinated touches"),
            F("content", "Recommended content and product fit"),
            F("strategy", "Success criteria and executive briefing"),
        ),
        "actions": {
            "Research": (F("detail", "Permitted organisational research and implications"),),
            "Stakeholder": (F("unit", "Business unit", "text"), F("role", "Buying role", "text"),
                            F("certainty", "Evidence status", "select", options=("Inferred role", "Verified contact")),
                            F("relationship", "Relationship and priorities"), F("email", "Verified business email", "email", False)),
            "Engagement": (F("channel", "Channel", "text"), F("detail", "Engagement or coordinated touch"),
                           F("outcome", "Outcome", "select", options=("Planned", "Engaged", "Meeting", "Buying signal"))),
            "Account change": (F("detail", "Verified change and business impact"), F("next_step", "Next action")),
        },
    },
    "campaigns": {
        "name": "Inbound Marketing & Demand Generation",
        "stages": ("Draft", "Review", "Approved", "Published", "Optimising", "Completed"),
        "fields": (
            F("objective", "Campaign objective"),
            F("segment", "Audience segment and audience questions"),
            F("claims", "Brand guide and approved product claims"),
            F("draft", "Content and landing-page brief"),
            F("seo", "SEO title and description"),
            F("nurture", "Nurture drafts and follow-up cadence"),
            F("variant", "Test variant and hypothesis"),
            F("channel", "Approved channel", "select", options=("Email", "Web", "Social", "Event", "Other")),
            F("scheduled", "Scheduled publish date", "date"),
            F("frequency", "Channel frequency limit and unsubscribe plan"),
        ),
        "actions": {
            "Audience research": (F("detail", "Audience question and supporting evidence"),),
            "Performance": (F("variant", "Test variant", "text"), F("traffic", "Qualified visits", "count"),
                            F("enquiries", "Enquiries", "count"), F("spend", "Attributed spend", "money"),
                            F("sent", "Delivered messages", "count"), F("opt_out", "Opt-outs", "count")),
            "Optimisation": (F("detail", "Optimisation finding and next test"),),
        },
    },
    "deals": {
        "name": "Sales Pipeline & Deal Strategy",
        "stages": ("Qualify", "Discovery", "Solution fit", "Commercial design", "Proposal", "Negotiation", "Won", "Lost"),
        "fields": (
            F("need", "Verified business need", required=False), F("budget", "Budget evidence", required=False),
            F("authority", "Authority evidence", required=False), F("timing", "Timing evidence", required=False),
            F("fit", "Product fit and capacity evidence", required=False),
            F("criteria", "Decision criteria and discovery questions", required=False),
            F("solution", "Solution and capacity plan", required=False),
            F("proposal", "Proposal draft and price reference", required=False),
            F("negotiation", "Negotiation options and limits", required=False),
            F("forecast", "Forecast value", "money", False), F("price", "Proposed price for approval", "money", False), F("close", "Forecast close date", "date", False),
            F("cost", "Estimated delivery cost", "money", False),
            F("handoff", "Delivery handoff or loss analysis", required=False),
        ),
        "actions": {
            "Discovery": (F("detail", "Meeting summary and evidenced commitments"),),
            "Risk": (F("detail", "Risk"), F("mitigation", "Mitigation and owner")),
            "Close actual": (F("value", "Confirmed value", "money"), F("cost", "Confirmed cost", "money", False)),
        },
    },
    "partners": {
        "name": "Partnerships & Channel Development",
        "stages": ("Shortlisted", "Assessed", "Engaged", "Due diligence", "Approved", "Onboarding", "Active", "Review", "Offboarded"),
        "fields": (
            F("category", "Partner model", "select", options=("Referral", "Reseller", "Implementation", "Strategic")),
            F("territory", "Target territory", "text"), F("fit", "Strategic fit and score rationale"),
            F("score", "Strategic fit score (0–100)", "score"),
            F("proposition", "Partner proposition and outreach draft"),
            F("commercial", "Commercial models, commissions and agreement inputs"),
            F("due_diligence", "Due diligence findings and legal reference"),
            F("onboarding", "Onboarding pack and enablement checklist"),
        ),
        "actions": {
            "Candidate evidence": (F("detail", "Permitted market or partner evidence"),),
            "Enablement": (F("detail", "Enablement milestone and co-sell plan"),),
            "Sourced revenue": (F("amount", "Recorded sourced revenue in record currency", "money"),),
            "Compliance incident": (F("detail", "Incident and remediation"),),
            "Review": (F("detail", "Partner performance and next action"),),
        },
    },
}
