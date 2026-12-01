"""Deterministic cash controls backed by the Finance service."""
import json
from datetime import date
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import Field

from .. import platform
from ..models import Form, Name, amount_minor
from .growth import fail, percent
from .shared import Money


class JournalLine(Form):
    account_id: UUID
    debit: Money
    credit: Money


class DraftJournal(Form):
    reference: Name
    memo: Name
    posted_on: date
    lines: Annotated[list[JournalLine], Field(min_length=2, max_length=60)]


def request(finance, tx, who, path, body=None):
    if not finance:
        fail("Start OpsTwin with Finance enabled to load authoritative balances and records.", 503)
    return finance.specialist_request(tx, who, path, body)


def valid_id(value):
    try:
        return str(UUID(value))
    except (ValueError, AttributeError, TypeError):
        fail("Enter a valid record ID.")


def minor(value):
    return amount_minor(Decimal(str(value)))


def period(item, value):
    return item["data"]["start"] <= value <= item["data"]["end"]


def journal_payload(tx, who, item, form, finance):
    if not period(item, form.posted_on.isoformat()):
        fail("The journal posting date must fall within this accounting period.")
    accounts = {str(line.account_id) for line in form.lines}
    debit = sum(amount_minor(line.debit) for line in form.lines)
    credit = sum(amount_minor(line.credit) for line in form.lines)
    if (len(accounts) < 2 or debit != credit or
            any(bool(line.debit) == bool(line.credit) for line in form.lines)):
        fail("Use one positive debit or credit per line, at least two accounts, and balanced totals.")
    ledger = request(finance, tx, who, "finance/ledger?currency=" + item["currency"])
    if not accounts <= {row["id"] for row in ledger["accounts"]}:
        fail("Choose chart-of-accounts IDs in this workspace.")
    return {"postedOn": form.posted_on.isoformat(), "memo": form.memo, "total_minor": debit,
            "lines": [{"accountId": str(line.account_id), "debit": f"{line.debit:.2f}", "credit": f"{line.credit:.2f}"}
                      for line in form.lines]}


def post_journal(finance, tx, who, item, event):
    if platform.organization(tx, who)["currency"] != item["currency"]:
        fail("Workspace currency changed. Use an accounting period in the current currency.", 409)
    payload = {key: value for key, value in event["data"].items() if key in {"postedOn", "memo", "lines"}}
    payload["reference"] = "OPS-" + event["id"]
    return request(finance, tx, who, "finance/ledger/journals", payload)


def invoice_intake(finance, tx, who, item, result):
    bill_id = valid_id(result["bill"])
    bill = request(finance, tx, who, "finance/vendor-bills/" + bill_id)
    if bill["currency"] != item["currency"]:
        fail("The bill is in a different currency.")
    if not period(item, bill["billDate"][:10]):
        fail("The bill date falls outside the accounting period.")
    result["bill"] = bill_id
    result["billed_minor"] = minor(bill["totalAmount"])
    result["bill_number"] = bill["billNumber"]
    result["actual_tax_minor"] = minor(bill["taxAmount"])
    result["exceptions"] = []
    if result["vendor"].casefold() != bill["vendorName"].casefold():
        result["exceptions"].append("Vendor name differs from validation evidence")
    if result["tax"] != result["actual_tax_minor"]:
        result["exceptions"].append("Finance bill tax differs from the verified amount")
    found = None
    if result.get("purchase"):
        found = tx.one("""SELECT p.status, p.currency, p.units, p.unit_cost_minor, s.name AS supplier, m.units AS received
                          FROM inv_purchases p JOIN inv_suppliers s ON p.organization_id = s.organization_id AND p.supplier_id = s.id
                          LEFT JOIN inv_movements m ON p.organization_id = m.organization_id AND p.id = m.purchase_id
                          WHERE p.organization_id = ? AND p.id = ?""", (who.organization_id, valid_id(result["purchase"])))
        if not found:
            fail("Select a purchase order from this workspace.", 404)
        if (found["status"] != "Received" or found["received"] != found["units"] or found["currency"] != bill["currency"] or
                found["supplier"].casefold() != bill["vendorName"].casefold() or
                found["units"] * found["unit_cost_minor"] != minor(bill["subtotalAmount"])):
            result["exceptions"].append("PO, receipt and bill do not agree on supplier, units or pre-tax amount")
    if not found:
        result["exceptions"].append("No purchase order attached")
    if bill["status"] in {"VOID", "REJECTED"}:
        result["exceptions"].append("The Finance bill is void or rejected")
    result["matched"] = not result["exceptions"]


def payment_draft(finance, tx, who, item, result):
    identifiers = [valid_id(line.strip()) for line in result.pop("bills").splitlines() if line.strip()]
    if not 1 <= len(identifiers) <= 20 or len(identifiers) != len(set(identifiers)):
        fail("Enter between 1 and 20 distinct approved bill IDs.")
    result["bills"] = []
    for identifier in identifiers:
        bill = request(finance, tx, who, "finance/vendor-bills/" + identifier)
        balance = minor(bill["totalAmount"]) - minor(bill["paidAmount"])
        if bill["status"] != "APPROVED" or bill["currency"] != item["currency"] or balance <= 0:
            fail("Every bill must be approved, unpaid and in the accounting period currency.")
        result["bills"].append({"id": identifier, "number": bill["billNumber"], "balance_minor": balance})
    result["total_minor"] = sum(bill["balance_minor"] for bill in result["bills"])


def reconcile(finance, tx, who, item, result, events):
    bank = next((row for row in events if row["action"] == "Bank line" and row["reference"] == result["bank"]), None)
    if not bank:
        fail("Select an imported or recorded bank line.")
    if any(row["data"]["bank"] == result["bank"] for row in events if row["action"] == "Bank exception"):
        fail("This statement line already has a reviewed disposition.", 409)
    payment_id = valid_id(result["payment"])
    matched = tx.all("""SELECT e.data FROM specialist_events e JOIN specialist_records r
                        ON e.organization_id = r.organization_id AND e.record_id = r.id
                        WHERE e.organization_id = ? AND r.kind = 'cash' AND e.action = 'Reconcile'""",
                     (who.organization_id,))
    if any(json.loads(row["data"])["payment"] == payment_id or json.loads(row["data"])["bank"] == result["bank"] for row in matched):
        fail("This bank line or Finance payment was already matched.", 409)
    if bank["data"]["direction"] == "In":
        payment = request(finance, tx, who, "finance/ledger/payment?id=" + payment_id)
        value, reference = payment["amount"], payment["referenceNumber"]
    else:
        payment = request(finance, tx, who, "finance/vendor-bills/" + payment_id)
        if payment["status"] != "PAID":
            fail("An outgoing line requires a settled vendor bill.")
        value, reference = payment["paidAmount"], payment["billNumber"]
    if (payment["currency"] != item["currency"] or minor(value) != bank["data"]["amount"] or
            not reference or reference.strip() != result["bank"]):
        fail("Bank reference, currency and amount must agree with the Finance payment.", 409)
    result["payment"] = payment_id
    result["amount_minor"] = minor(value)


def metrics(item, events):
    active = [row for row in events if row["action"] == "Invoice intake"]
    resolved = {row["data"]["event"] for row in events if row["action"] == "Exception resolved"}
    cash = item["data"]["opening"]
    for row in events:
        if row["action"] == "Cash forecast line":
            forecast = row["data"]
            cash += forecast["amount"] * (1 if forecast["direction"] == "In" else -1)
    actual = next((row["data"]["balance"] for row in events if row["action"] == "Cash actual"), None)
    closed = next((row["created_at"] for row in events if row["action"] == "Stage · Closed"), None)
    matched = sum(row["data"]["matched"] for row in active)
    return {"matched_percent": percent(matched, len(active)), "exception_percent": percent(len(active) - matched, len(active)),
            "open_exceptions": sum(not row["data"]["matched"] and row["id"] not in resolved for row in active),
            "closing_cash_minor": cash, "forecast_error_percent": percent(abs(cash - actual), abs(actual)) if actual else None,
            "bank_lines": sum(row["action"] == "Bank line" for row in events),
            "bank_matches": sum(row["action"] == "Reconcile" for row in events),
            "close_days": (date.fromisoformat(closed[:10]) - date.fromisoformat(item["data"]["end"])).days if closed else None}
