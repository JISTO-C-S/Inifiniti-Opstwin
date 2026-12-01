"""Integration coverage against the actual Nest API and an isolated finance schema."""
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from opstwin.app import create_app
from opstwin.finance_runtime import finance_service

PASSWORD = "temporary QA password"


@unittest.skipUnless(os.getenv("OPSTWIN_TEST_FINANCE_DATABASE_URL"), "Set a finance PostgreSQL test URI")
class FinanceIntegrationTests(unittest.TestCase):
    def test_crm_to_finance_and_approval_workflow(self):
        finance_url = os.environ["OPSTWIN_TEST_FINANCE_DATABASE_URL"]
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"OPSTWIN_FINANCE_DATABASE_URL": finance_url}):
            self.run_workflow(Path(temp) / "core.db")

    def run_workflow(self, db):
        with finance_service() as finance:
            app = create_app(db, demo=False, finance=finance, allow_registration=True)
            with TestClient(app) as owner, TestClient(app) as employee, TestClient(app) as outsider:
                self.check_workflow(owner, employee, outsider)

    def check_workflow(self, owner, employee, outsider):
        core, finance = "/api/v1", "/api/operations"
        self.call(outsider, "GET", finance + "/session", status=401)
        self.call(outsider, "GET", finance + "/finance/invoices", status=401)
        profile = self.call(owner, "POST", core + "/auth/register", {
            "organization": "Halcyon Services", "name": "Core Owner",
            "email": "owner@example.test", "password": PASSWORD,
        }, status=201)
        org = profile["workspace"]["id"]
        other = self.call(outsider, "POST", core + "/auth/register", {
            "organization": "Other Company", "name": "Other Owner",
            "email": "other@example.test", "password": PASSWORD,
        }, status=201)["workspace"]["id"]
        invite = self.call(owner, "POST", core + "/invitations", {
            "email": "payroll@example.test", "role": "finance_user",
        }, org, 201)
        self.call(employee, "POST", core + "/invitations/accept", {
            "token": invite["join_path"].split("=")[1], "name": "Accounts Staff", "password": PASSWORD,
        })
        self.assertEqual(self.call(employee, "GET", finance + "/session")["role"], "FINANCE_USER")

        customer = self.call(owner, "POST", core + "/customers", {
            "name": "Client Company", "contact": "Client Contact", "email": "client@example.test",
        }, org, 201)
        lead = self.call(owner, "POST", core + "/leads", {
            "title": "Client portal implementation", "customer_id": customer["id"], "stage": "Won",
        }, org, 201)
        project = self.call(owner, "POST", core + f"/leads/{lead['id']}/convert", {}, org, 201)
        options = self.call(employee, "GET", finance + "/project-options")["items"]
        self.assertEqual(options[0]["id"], project["id"])
        self.assertEqual(options[0]["clientEmail"], "client@example.test")
        self.assertEqual(self.call(outsider, "GET", finance + "/project-options")["items"], [])

        item = {"description": "Discovery", "quantity": "1.00", "unitPrice": "500.00", "taxRatePercent": "18.00"}
        quote_form = {
            "projectId": project["id"], "quoteNumber": "QT-QA-1", "clientName": "Client Company",
            "validUntil": "2030-01-01T00:00:00Z", "items": [item],
        }
        self.call(outsider, "POST", finance + "/finance/quotes", quote_form, other, 404)
        quote = self.call(employee, "POST", finance + "/finance/quotes", quote_form, org, 201)
        self.assertEqual(quote["totalAmount"], "590")
        conversion = finance + f"/finance/quotes/{quote['id']}/convert"
        headers = {"X-OpsTwin-Request": "1", "X-Workspace-ID": org}
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(lambda _: employee.post(conversion, headers=headers), range(2)))
        self.assertEqual(sum(response.status_code == 201 for response in replies), 1)
        invoice = next(response.json() for response in replies if response.status_code == 201)
        self.assertEqual(invoice["projectId"], project["id"])
        invoice_path = finance + f"/finance/invoices/{invoice['id']}"
        self.call(outsider, "GET", invoice_path, status=404)
        self.call(owner, "PATCH", invoice_path + "/status", {"status": "SENT"}, org)
        paid = self.call(employee, "POST", invoice_path + "/payments", {
            "amount": "150.00", "paymentMethod": "UPI", "idempotencyKey": "test-payment-1",
        }, org, 201)
        self.assertEqual(paid["status"], "PARTIALLY_PAID")
        csv = self.call(owner, "GET", finance + "/finance/invoices/export", raw=True)
        self.assertIn(invoice["invoiceNumber"], csv.text)
        self.assertIn("text/csv", csv.headers["content-type"])

        expense = self.call(employee, "POST", finance + "/finance/expenses", {
            "projectId": project["id"], "title": "Testing lab", "amount": "100.00",
            "category": "SOFTWARE", "expenseDate": "2026-11-27T00:00:00Z",
        }, org, 201)
        approval = self.call(employee, "POST", finance + f"/approvals/expenses/{expense['id']}/submit", {}, org, 201)
        decision = {"decision": "APPROVED", "reason": "Verified receipt"}
        self.call(employee, "POST", finance + f"/approvals/{approval['id']}/decision", decision, org, 403)
        self.call(owner, "POST", finance + f"/approvals/{approval['id']}/decision", decision, org, 201)
        expense_read = self.call(employee, "GET", finance + f"/finance/expenses/{expense['id']}")
        self.assertEqual(expense_read["status"], "APPROVED")
        notifications = self.call(employee, "GET", finance + "/notifications")
        self.assertGreater(notifications["unreadCount"], 0)
        updated = self.call(owner, "POST", finance + f"/finance/expenses/{expense['id']}/reimburse", {}, org, 201)
        self.assertEqual(updated["status"], "REIMBURSED")

        bill = self.call(employee, "POST", finance + "/finance/vendor-bills", {
            "projectId": project["id"], "billNumber": "BILL-QA-1", "vendorName": "Testing Vendor",
            "dueDate": "2030-01-01T00:00:00Z", "subtotalAmount": "500.00",
        }, org, 201)
        bill_approval = self.call(employee, "POST", finance + f"/approvals/vendor-bills/{bill['id']}/submit", {}, org, 201)
        self.call(owner, "POST", finance + f"/approvals/{bill_approval['id']}/decision", decision, org, 201)
        bill = self.call(employee, "GET", finance + f"/finance/vendor-bills/{bill['id']}")
        self.assertEqual(bill["status"], "APPROVED")

        workspace = {"organization": "Halcyon Services", "timezone": "Asia/Kolkata", "currency": "USD"}
        self.call(owner, "PUT", core + "/workspace", workspace, org)
        order_lead = self.call(owner, "POST", core + "/leads", {
            "title": "Billable order", "customer_id": customer["id"], "stage": "Won", "amount": "995.55",
        }, org, 201)
        order_project = self.call(owner, "POST", core + f"/leads/{order_lead['id']}/convert", {}, org, 201)
        orders_core = core + "/suite/sales/orders"
        order = self.call(owner, "POST", orders_core, {
            "lead_id": order_lead["id"], "order_number": "ORDER-QA",
        }, org, 201)
        order_path = finance + f"/sales-orders/{order['id']}/invoice"
        due = {"due_on": "2030-02-03"}
        self.call(employee, "POST", order_path, due, org, 404)
        self.call(owner, "PATCH", f"{orders_core}/{order['id']}", {"status": "Confirmed"}, org)
        self.call(owner, "PUT", core + "/workspace", {**workspace, "currency": "INR"}, org)
        order_results = self.call(employee, "GET", finance + "/sales-orders?q=ORDER-QA")
        self.assertEqual([item["id"] for item in order_results["items"]], [order["id"]])
        self.call(outsider, "POST", order_path, due, other, 404)
        self.call(employee, "POST", finance + "/finance/invoices/from-sales-order", {}, org, 404)
        with ThreadPoolExecutor(max_workers=2) as pool:
            drafts = list(pool.map(lambda _: self.call(employee, "POST", order_path, due, org, 201), range(2)))
        draft = drafts[0]
        self.assertEqual(draft["id"], drafts[1]["id"])
        self.assertEqual(draft["sourceSalesOrderId"], order["id"])
        self.assertEqual(draft["projectId"], order_project["id"])
        self.assertEqual(draft["status"], "DRAFT")
        self.assertEqual(draft["currency"], "USD")
        self.assertEqual(draft["totalAmount"], "995.55")
        self.call(owner, "PATCH", finance + f"/finance/invoices/{draft['id']}/status", {"status": "SENT"}, org)
        summary = self.call(owner, "GET", finance + "/dashboard/summary")
        self.assertEqual(summary["currency"], "INR")
        self.assertEqual(summary["kpis"]["totalOutstandingAmount"], "440.00")
        command = self.call(owner, "GET", core + "/suite/command/dashboard")
        receivables = next(kpi for kpi in command["metrics"] if kpi["key"] == "receivables")
        self.assertEqual(receivables["actual"], 44000)
        self.assertEqual(receivables["unit"], "INR")
        self.assertTrue(receivables["as_of"])
        self.assertIn(draft["id"], [row["id"] for row in summary["outstandingInvoices"]])

        ledger = finance + "/finance/ledger"
        ledger_role = self.call(owner, "POST", core + "/invitations", {
            "email": "ledger-observer@example.test", "role": "employee",
        }, org, 201)
        with TestClient(owner.app) as observer:
            self.call(observer, "POST", core + "/invitations/accept", {
                "token": ledger_role["join_path"].split("=")[1], "name": "Observer", "password": PASSWORD,
            })
            self.call(observer, "GET", ledger, status=403)
        asset = {"code": "1000", "name": "Bank", "type": "ASSET"}
        cash = self.call(owner, "POST", ledger + "/accounts", asset, org, 201)
        revenue = self.call(employee, "POST", ledger + "/accounts", {
            "code": "4000", "name": "Services", "type": "REVENUE",
        }, org, 201)
        self.call(employee, "POST", ledger + "/accounts", asset, org, 409)
        posting = {"reference": "QA-JOURNAL", "memo": "Service receipt", "postedOn": "2026-11-27", "lines": [
            {"accountId": cash["id"], "debit": "100.50", "credit": "0"},
            {"accountId": revenue["id"], "debit": "0", "credit": "100.00"},
        ]}
        self.call(employee, "POST", ledger + "/journals", posting, org, 400)
        posting["lines"][1]["credit"] = "100.50"
        self.call(outsider, "POST", ledger + "/journals", posting, other, 400)
        self.call(employee, "POST", ledger + "/journals", posting, org, 201)
        self.call(employee, "POST", ledger + "/journals", posting, org, 409)
        report = self.call(owner, "GET", ledger)
        self.assertEqual([account["balance"] for account in report["accounts"]], ["100.50", "-100.50"])
        self.assertEqual(self.call(owner, "GET", ledger + "?through=2026-11-26")["journals"], [])
        self.assertEqual(self.call(outsider, "GET", ledger)["accounts"], [])

        overview = self.call(owner, "GET", finance + "/dashboard/workspace")
        self.assertEqual(overview["financialSummary"]["totalInvoiced"], "590.00")
        self.assertEqual(overview["financialSummary"]["totalCollected"], "150.00")
        self.assertEqual(overview["quotations"], 1)
        self.assertEqual(overview["journals"], 1)
        other_overview = self.call(outsider, "GET", finance + "/dashboard/workspace")
        self.assertEqual(other_overview["financialSummary"]["totalInvoiced"], "0.00")
        self.assertEqual(other_overview["outstandingInvoices"], [])
        activity = self.call(owner, "GET", core + "/audit?limit=100")
        actions = [entry["action"] for entry in activity["items"]]
        self.assertIn("Finance · Invoice payment recorded", actions)
        self.assertIn("Finance · Ledger journal posted", actions)
        self.assertIn("Project created", actions)
        first = self.call(owner, "GET", core + "/audit?limit=3")
        next_page = self.call(owner, "GET", core + "/audit?limit=3&offset=3")
        self.assertEqual(first["items"] + next_page["items"], activity["items"][:6])
        self.assertFalse(activity["finance_unavailable"])
        other_audit = self.call(outsider, "GET", core + "/audit")
        self.assertFalse(any(event["action"].startswith("Finance ·") for event in other_audit["items"]))
        self.call(owner, "GET", finance + "/bridge/audit/" + org, status=404)
        legacy = owner.get("/operations/?tab=quotes", follow_redirects=False)
        self.assertEqual(legacy.headers["location"], "/#finance-quotes")
        self.assertEqual(owner.get("/operations/", follow_redirects=False).headers["location"], "/#overview")
        self.assertEqual(owner.get("/operations/content/").headers["x-frame-options"], "SAMEORIGIN")
        self.assertEqual(owner.get("/").headers["x-frame-options"], "DENY")

        staff = self.call(owner, "POST", core + "/invitations", {
            "email": "scope@example.test", "role": "employee",
        }, org, 201)
        with TestClient(owner.app) as restricted:
            self.call(restricted, "POST", core + "/invitations/accept", {
                "token": staff["join_path"].split("=")[1], "name": "Staff", "password": PASSWORD,
            })
            scope = self.call(restricted, "GET", finance + "/dashboard/workspace")
            self.assertNotIn("totalInvoiced", scope["financialSummary"])
            self.assertEqual(scope["financialSummary"]["totalApprovedExpenses"], "0.00")
            self.assertEqual(scope["outstandingInvoices"], [])
            self.assertIsNone(scope["journals"])
            self.call(restricted, "GET", core + "/audit", status=403)
            self.assertIsNone(scope["bills"])
            sections = self.call(restricted, "GET", core + "/suite/workspace-overview")["sections"]
            self.assertNotIn("HR & People", [section["name"] for section in sections])
            self.assertNotIn("Team & access", [section["name"] for section in sections])

        base = core + "/suite/specialist"
        age = self.call(owner, "GET", base + "/cash/ageing")
        self.assertIn("overdue1to30", age["receivables"])
        self.assertEqual(age["currency"], "INR")
        high = {**posting, "reference": "QA-HIGH", "lines": [
            {"accountId": cash["id"], "debit": "100001.00", "credit": "0"},
            {"accountId": revenue["id"], "debit": "0", "credit": "100001.00"},
        ]}
        self.call(employee, "POST", ledger + "/journals", high, org, 403)
        cash_period = self.call(owner, "POST", base + "/cash", {
            "title": "November close", "data": {"start": "2026-11-01", "end": "2026-11-30",
                                             "opening": "0", "policy": "Independent journal approval"}},
            org, 201)
        cash_path = base + "/cash/" + cash_period["id"]
        draft = self.call(owner, "POST", cash_path + "/journals", {
            "reference": "Source journal 1", "memo": high["memo"], "posted_on": high["postedOn"],
            "lines": [{"account_id": line["accountId"], "debit": line["debit"], "credit": line["credit"]}
                      for line in high["lines"]]}, org, 201)
        approval = {"event_id": draft["id"], "evidence": "Independent and checked"}
        self.call(owner, "POST", cash_path + "/event-approval", approval, org, 403)
        self.call(employee, "POST", cash_path + "/event-approval", approval, org)
        self.call(owner, "POST", cash_path + "/post-journal", approval, org, 403)
        posted = self.call(employee, "POST", cash_path + "/post-journal", approval, org)
        self.assertEqual(self.call(employee, "POST", cash_path + "/post-journal", approval, org), posted)
        self.assertIn(posted["journal_id"], [row["id"] for row in self.call(owner, "GET", ledger)["journals"]])

        self.call(owner, "GET", finance + "/dashboard/reports")
        self.call(owner, "PUT", core + "/team/" + self.call(employee, "GET", finance + "/session")["id"],
                  {"role": "finance_user", "active": False}, org, 204)
        self.call(employee, "GET", finance + "/finance/invoices", status=401)

    def call(self, client, method, path, data=None, workspace=None, status=200, raw=False):
        headers = {"X-OpsTwin-Request": "1"}
        if workspace:
            headers["X-Workspace-ID"] = workspace
        response = client.request(method, path, json=data, headers=headers)
        self.assertEqual(response.status_code, status, response.text)
        return response if raw else (None if status == 204 else response.json())
