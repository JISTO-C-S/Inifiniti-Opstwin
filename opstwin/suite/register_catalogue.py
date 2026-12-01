"""Business record types and their lifecycle rules."""
from dataclasses import dataclass
from typing import AbstractSet

from .shared import ADMIN, HR, IT

SALES = ADMIN | {"sales_manager", "sales"}
FINANCE = ADMIN | {"finance_user", "department_manager"}
MANAGERS = ADMIN | {"department_manager"}
STAFF = frozenset()  # Any active member. Visibility is scoped to the creator.


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: str = "text"
    required: bool = True
    options: tuple[str, ...] = ()


@dataclass(frozen=True)
class Register:
    title: str
    record: str
    roles: AbstractSet[str]
    stages: tuple[str, ...]
    fields: tuple[Field, ...]
    privileged: AbstractSet[str] = frozenset()
    self_service: bool = False


F = Field
R = Register
REGISTERS = {
    "org-units": R("Organisation structure", "organisation unit", ADMIN, ("Active", "Retired"), (
        F("kind", "Unit type", "select", options=("Legal entity", "Branch", "Department", "Cost centre")),
        F("code", "Unit code"), F("parent", "Parent unit", "org-unit", False),
        F("location", "Location", required=False), F("lead", "Unit lead", "member", False),
    )),
    "campaigns": R("Marketing", "campaign", SALES, ("Planned", "Active", "Completed"), (
        F("channel", "Channel", "select", options=("Email", "Social", "Event", "Referral", "Web", "Other")),
        F("audience", "Target audience"), F("budget", "Campaign budget", "money"),
        F("spent", "Actual spend", "money", False), F("leads", "Attributed lead count", "integer", False),
    )),
    "leave": R("Leave & scheduling", "leave request", STAFF, ("Pending", "Approved", "Taken"), (
        F("kind", "Leave type", "select", options=("Annual", "Sick", "Unpaid", "Other")),
        F("start", "First leave day", "date"), F("end", "Last leave day", "date"),
    ), HR, True),
    "shifts": R("Shift rosters", "shift", HR, ("Scheduled", "Completed"), (
        F("employee", "Assigned member", "member"), F("date", "Shift date", "date"),
        F("start", "Start time", "time"), F("end", "End time", "time"), F("location", "Shift location"),
    )),
    "performance": R("Performance & learning", "development goal", HR, ("Planned", "In progress", "Reviewed"), (
        F("employee", "Employee", "member"), F("objective", "Goal or training outcome"),
        F("reviewer", "Reviewer", "member", False), F("result", "Review or certification result", required=False),
    )),
    "budgets": R("Budget & financial planning", "budget line", FINANCE, ("Draft", "Submitted", "Approved", "Closed"), (
        F("unit", "Organisation unit", "org-unit", False), F("account", "Budget category"),
        F("start", "Period start", "date"), F("end", "Period end", "date"),
        F("plan", "Approved-plan amount", "money"), F("actual", "Actual amount", "money", False),
        F("forecast", "Forecast amount", "money", False),
    ), ADMIN),
    "service": R("Customer service", "customer case", SALES | {"department_manager"}, ("New", "In progress", "Resolved", "Closed"), (
        F("customer", "CRM customer", "customer"), F("priority", "Priority", "select", options=("Low", "Normal", "High", "Urgent")),
        F("agent", "Case owner", "member", False), F("resolution", "Resolution", required=False),
    )),
    "legal": R("Legal & compliance", "obligation", ADMIN, ("Open", "In review", "Closed"), (
        F("kind", "Record type", "select", options=("Contract obligation", "Licence", "Filing", "Insurance", "Policy")),
        F("counterparty", "Counterparty or authority"), F("owner", "Responsible member", "member"),
        F("reference", "Agreement or evidence reference", required=False),
    )),
    "subscriptions": R("Contracts & subscriptions", "subscription", FINANCE | {"sales_manager"}, ("Draft", "Active", "Ended"), (
        F("customer", "CRM customer", "customer"), F("reference", "Contract reference"),
        F("rate", "Recurring amount", "money"), F("billing", "Billing interval", "select", options=("Monthly", "Quarterly", "Annual")),
        F("seats", "Seat count", "integer"), F("start", "Effective date", "date"),
    )),
    "partners": R("Partner management", "partner", ADMIN | {"sales_manager"}, ("Review", "Active", "Offboarded"), (
        F("kind", "Partner type", "select", options=("Reseller", "Referral", "Consultant", "Franchise", "Strategic")),
        F("territory", "Territory"), F("contact", "Contact email", "email"),
        F("owner", "Relationship owner", "member"), F("reference", "Agreement reference", required=False),
    )),
    "risks": R("Risk & internal controls", "risk", ADMIN, ("Identified", "Mitigating", "Closed"), (
        F("category", "Risk category", "select", options=("Operational", "Financial", "Compliance", "Security", "Delivery")),
        F("likelihood", "Likelihood (1–5)", "score"), F("impact", "Impact (1–5)", "score"),
        F("owner", "Control owner", "member"), F("control", "Mitigation or control"),
    )),
    "facilities": R("Facilities", "facility request", STAFF, ("Submitted", "Scheduled", "Completed"), (
        F("site", "Office or site"),
        F("kind", "Request type", "select", options=("Maintenance", "Cleaning", "Supplies", "Room", "Visitor", "Safety")),
        F("assignee", "Responsible member", "member", False),
    ), MANAGERS, True),
    "requests": R("Department requests", "department request", STAFF, ("Submitted", "Approved", "Completed"), (
        F("kind", "Request category", "select", options=("Travel", "Stationery", "Vehicle", "Meeting", "Administration")),
        F("unit", "Organisation unit", "org-unit", False), F("cost", "Estimated cost", "money", False),
    ), MANAGERS, True),
    "integrations": R("Integration management", "integration", IT, ("Planned", "Connected", "Retired"), (
        F("system", "External system"), F("owner", "Integration owner", "member"),
        F("direction", "Data direction", "select", options=("Inbound", "Outbound", "Bidirectional")),
        F("data", "Data mapping or runbook reference"),
    )),
    "field-visits": R("Field workforce", "field visit", STAFF, ("Planned", "Visited", "Closed"), (
        F("site", "Visit site"), F("purpose", "Visit purpose"),
        F("result", "Visit outcome", required=False),
    ), MANAGERS, True),
    "industry": R("Industry configuration", "operating profile", ADMIN, ("Draft", "Active", "Retired"), (
        F("industry", "Operating model", "select", options=("Professional services", "Trading", "Manufacturing", "Construction",
                                                           "Education", "Healthcare administration", "Retail", "Technology", "Non-profit")),
        F("unit", "Organisation unit", "org-unit", False), F("terminology", "Terminology and process conventions"),
        F("kpis", "KPI definitions"),
    )),
}
