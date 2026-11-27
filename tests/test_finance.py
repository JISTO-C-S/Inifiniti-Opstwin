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
