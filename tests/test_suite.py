"""End-to-end API checks for the department modules."""
import base64
import os
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit
from uuid import uuid4

from fastapi.testclient import TestClient

from opstwin.app import create_app

PASSWORD = "temporary workspace password 52"


class SuiteTests(unittest.TestCase):
    def setUp(self):
        base = os.environ.get("OPSTWIN_TEST_POSTGRES_URL")
        if base:
            import psycopg
            schema = "suite_" + uuid4().hex
            connection = psycopg.connect(base, autocommit=True)
            connection.execute("CREATE SCHEMA " + schema)
            self.addCleanup(connection.close)
            self.addCleanup(connection.execute, "DROP SCHEMA " + schema + " CASCADE")
            address = urlsplit(base)
            params = dict(parse_qsl(address.query))
            params["options"] = "-c search_path=" + schema
            database = urlunsplit(address._replace(query=urlencode(params, quote_via=quote)))
        else:
            temp = tempfile.TemporaryDirectory()
            self.addCleanup(temp.cleanup)
            database = Path(temp.name) / "db.sqlite"
        self.app = create_app(database, demo=False, allow_registration=True)
        self.owner = self.enter(TestClient(self.app))
        self.owner_profile = self.register(self.owner, "owner@example.test", "Team A")
        self.org = self.owner_profile["workspace"]["id"]
        self.owner_id = self.owner_profile["user"]["id"]

    def enter(self, client):
        client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        return client

    def request(self, method, path, payload=None, *, client=None, status=200, org=None, raw=False):
        headers = {"X-OpsTwin-Request": "1"}
        actual_org = org if org is not None else getattr(self, "org", None)
        if actual_org:
            headers["X-Workspace-ID"] = actual_org
        response = (client or self.owner).request(method, "/api/v1" + path, headers=headers, json=payload)
        self.assertEqual(response.status_code, status, response.text)
        if raw:
            return response
        return response.json() if response.content else None

    def register(self, client, email, organization):
        return self.request("POST", "/auth/register", {
            "email": email, "password": PASSWORD, "organization": organization, "name": organization,
        }, client=client, status=201)

    def invite(self, role, name):
        recipient = f"{name.lower().replace(' ', '')}@example.test"
        record = self.request("POST", "/invitations", {"email": recipient, "role": role}, status=201)
        member = self.enter(TestClient(self.app))
        profile = self.request("POST", "/invitations/accept", {
            "token": record["join_path"].split("=", 1)[1], "name": name, "password": PASSWORD,
        }, client=member)
        return member, profile["user"]["id"], recipient

    def lead(self, title="Onboarding rollout"):
        customer = self.request("POST", "/customers", {"name": "Kite Accounts"}, status=201)
        return self.request("POST", "/leads", {"customer_id": customer["id"], "title": title,
                                             "stage": "Won", "amount": "1250.00"}, status=201)

    def test_recruitment_attendance_and_scoped_payroll(self):
        employee_client, member, email = self.invite("employee", "Priya Rao")
        outsider, _, _ = self.invite("employee", "Finance Observer")
        hr, _, _ = self.invite("hr_manager", "People Lead")
        section = "/suite/hr"
        self.request("GET", section + "/candidates", client=employee_client, status=403)
        candidate = self.request("POST", section + "/candidates", {
            "full_name": "Priya Rao", "email": email, "position": "Developer",
        }, client=hr, status=201)
        path = section + "/candidates/" + candidate["id"]
        hire = {"department": "Engineering", "starts_on": "2026-11-27", "base_pay": "48000", "user_id": member}
        self.request("POST", path + "/hire", hire, client=hr, status=409)
        self.request("PATCH", path, {"stage": "Offered"}, client=hr)
        employee = self.request("POST", path + "/hire", hire, client=hr, status=201)
        self.request("POST", path + "/hire", hire, client=hr, status=409)
        self.request("POST", section + "/attendance", {"action": "Check in"}, client=employee_client)
        self.request("POST", section + "/attendance", {"action": "Check in"}, client=employee_client, status=409)
        attendance = self.request("POST", section + "/attendance", {"action": "Check out"}, client=employee_client)
        self.assertIsNotNone(attendance["ended_at"])
        body = {"employee_id": employee["id"], "period": "2026-11", "additions": "1000", "deductions": "500"}
        draft = self.request("POST", section + "/payroll", body, client=hr, status=201)
        self.assertEqual(draft["net_minor"], 4_850_000)
        self.assertEqual(self.request("GET", section + "/payroll", client=employee_client)["total"], 0)
        self.assertEqual(self.request("GET", section + "/employees", client=outsider)["total"], 0)
        self.request("POST", section + "/payroll", body, client=hr, status=409)
        self.request("PATCH", section + "/payroll/" + draft["id"], {"status": "Approved"}, client=hr)
        self.request("PATCH", section + "/payroll/" + draft["id"], {"status": "Paid", "reference": "QA bank ref"}, client=hr)
        self.assertEqual(self.request("GET", section + "/payroll", client=employee_client)["items"][0]["status"], "Paid")
        self.assertEqual(self.request("GET", section + "/payroll", client=outsider)["total"], 0)

    def test_project_planning_order_and_workflow(self):
        worker, assignee, _ = self.invite("employee", "Assigned Worker")
        stranger, _, _ = self.invite("employee", "Other Worker")
        self.request("POST", "/suite/workflows/rules", {
            "title": "Assign kickoff", "event": "Project created", "action": "Assign project task", "recipient_id": assignee,
        }, status=201)
        lead = self.lead()
        conversion = "/leads/" + lead["id"] + "/convert"
        project = self.request("POST", conversion, {}, status=201)
        self.request("POST", conversion, {})
        path = "/suite/planning/" + project["id"]
        tasks = self.request("GET", path + "/tasks", client=worker)
        self.assertEqual(tasks["total"], 1)
        self.request("GET", path + "/tasks", client=stranger, status=404)
        self.request("PATCH", path + "/tasks/" + tasks["items"][0]["id"], {"status": "Completed"}, client=worker)
        self.request("PATCH", path, {"deadline": "2027-03-20"})
        marker = self.request("POST", path + "/milestones", {"title": "Pilot", "due_on": "2027-02-20"}, status=201)
        task = self.request("POST", path + "/tasks", {"title": "QA", "assignee_id": assignee,
                                                     "milestone_id": marker["id"], "due_on": "2025-02-20"}, status=201)
        self.assertEqual(task["milestone_id"], marker["id"])
        self.request("PUT", path + "/resources", {"user_id": assignee, "responsibility": "QA", "planned_hours": 12})
        self.request("PUT", path + "/resources", {"user_id": assignee, "responsibility": "QA", "planned_hours": 16})
        self.assertEqual(self.request("GET", path + "/resources", client=worker)["items"][0]["planned_hours"], 16)
        order = self.request("POST", "/suite/sales/orders", {"lead_id": lead["id"], "order_number": "SO-001"}, status=201)
        self.assertEqual(order["total_minor"], 125000)
        self.request("PATCH", "/suite/sales/orders/" + order["id"], {"status": "Confirmed"})
        self.request("PATCH", "/suite/sales/orders/" + order["id"], {"status": "Fulfilled"})
        self.request("POST", "/suite/sales/orders", {"lead_id": lead["id"], "order_number": "SO-002"}, status=409)
        runs = self.request("GET", "/suite/workflows/runs")
        self.assertEqual(runs["total"], 1)
        self.assertEqual(self.request("GET", "/suite/analytics", client=worker)["metrics"]["Overdue tasks"], 1)
        answer = self.request("POST", "/suite/assistant", {"question": "Show overdue tasks"}, client=worker)
        self.assertIn("Overdue tasks: 1", answer["answer"])
        self.assertNotIn("Active employees", answer["answer"])
        self.assertGreater(self.request("GET", "/suite/notices", client=worker)["total"], 0)

    def test_procurement_receipts_and_stock_transfer(self):
        buyer, _, _ = self.invite("inventory_manager", "Inventory Staff")
        path = "/suite/inventory"
        warehouse = self.request("POST", path + "/warehouses", {"name": "Office", "location": "Kochi"}, client=buyer, status=201)
        secondary = self.request("POST", path + "/warehouses", {"name": "Store", "location": "Thrissur"}, client=buyer, status=201)
        supplier = self.request("POST", path + "/suppliers", {"name": "Tech Parts"}, client=buyer, status=201)
        product = self.request("POST", path + "/items", {"name": "USB Cable", "sku": "USB-1", "unit": "pcs", "reorder_level": 5},
                               client=buyer, status=201)
        self.request("POST", "/suite/workflows/rules", {
            "title": "Owner reviews purchases", "event": "Purchase submitted", "action": "Route approval", "recipient_id": self.owner_id,
        }, status=201)
        order = self.request("POST", path + "/purchases", {
            "supplier_id": supplier["id"], "warehouse_id": warehouse["id"], "item_id": product["id"], "units": 12, "unit_cost": "220.00",
        }, client=buyer, status=201)
        event = path + "/purchases/" + order["id"] + "/transition"
        self.request("POST", event, {"action": "Submit"}, client=buyer)
        self.request("POST", event, {"action": "Approve"}, client=buyer, status=403)
        self.request("POST", event, {"action": "Approve"})
        self.request("POST", event, {"action": "Receive"}, client=buyer)
        self.request("POST", event, {"action": "Receive"}, client=buyer)
        move = {"item_id": product["id"], "warehouse_id": warehouse["id"], "units": 5,
                "destination_id": secondary["id"], "action": "Transfer", "reason": "Store allocation"}
        self.request("POST", path + "/movements", move, status=201)
        self.request("POST", path + "/movements", {**move, "units": 8}, status=409)
        stock = self.request("GET", path + "/stock")["items"]
        self.assertEqual({row["warehouse_name"]: row["balance"] for row in stock}, {"Office": 7, "Store": 5})
        self.assertEqual(self.request("GET", path + "/movements")["total"], 3)

    def test_documents_chat_it_and_workspace_isolation(self):
        reviewer, review_id, _ = self.invite("employee", "Document Reviewer")
        colleague, colleague_id, _ = self.invite("employee", "Team Colleague")
        outsider = self.enter(TestClient(self.app))
        other = self.register(outsider, "other@example.test", "Team B")["workspace"]["id"]
        self.request("POST", "/suite/workflows/rules", {
            "title": "Document review", "event": "Document submitted", "action": "Route approval", "recipient_id": review_id,
        }, status=201)
        payload = {"title": "Support procedures", "filename": "procedure.txt",
                   "content_base64": base64.b64encode(b"First revision").decode()}
        record = self.request("POST", "/suite/documents/content", payload, status=201)
        self.request("POST", "/suite/documents/content", {**payload, "document_id": record["id"],
                     "content_base64": base64.b64encode(b"Second revision").decode()}, status=201)
        path = "/suite/documents/" + record["id"]
        self.request("GET", path + "/versions/1/download", client=colleague, status=404)
        self.request("GET", path + "/versions/1/download", client=outsider, org=other, status=404)
        self.request("POST", path + "/versions/2/submit", {})
        self.request("GET", path + "/versions/1/download", client=reviewer, status=404)
        self.request("POST", path + "/versions/2/decision", {"decision": "Approved", "reason": "Checked"},
                     client=reviewer)
        new = self.request("GET", path + "/versions/2/download", client=reviewer, raw=True)
        self.assertEqual(new.content, b"Second revision")
        self.request("POST", path + "/shares", {"user_id": colleague_id})
        original = self.request("GET", path + "/versions/1/download", client=colleague, raw=True)
        self.assertEqual(original.content, b"First revision")
        self.request("DELETE", path + "/shares/" + colleague_id, status=204)
        self.request("GET", path + "/versions/1/download", client=colleague, status=404)
        chat = self.request("POST", "/suite/communication/channels", {"name": "Delivery"}, status=201)
        chat_path = "/suite/communication/channels/" + chat["id"] + "/messages"
        self.request("POST", chat_path, {"body": "Ready for pilot"}, client=reviewer, status=201)
        self.assertEqual(self.request("GET", chat_path, client=colleague)["items"][0]["body"], "Ready for pilot")
        self.request("GET", chat_path, client=outsider, org=other, status=404)
        meeting = self.request("POST", "/suite/communication/meetings", {
            "title": "Kickoff", "starts_at": "2026-11-27T13:00:00+05:30", "duration_minutes": 30,
        }, status=201)
        self.assertTrue(meeting["join_url"].startswith("https://meet.jit.si/"))
        self.request("POST", "/suite/communication/meetings", {
            "title": "Invalid meeting", "starts_at": "2026-11-27T13:00:00+05:30",
            "duration_minutes": 30, "join_url": "javascript:alert(1)",
        }, status=422)

        kit = self.request("POST", "/suite/it/assets", {"asset_tag": "LT-01", "name": "Dell laptop",
                           "category": "Laptop", "status": "Assigned", "assignee_id": review_id}, status=201)
        issue = self.request("POST", "/suite/it/tickets", {"title": "Battery alert", "asset_id": kit["id"]},
                             client=reviewer, status=201)
        issue_path = "/suite/it/tickets/" + issue["id"]
        self.request("PATCH", issue_path, {"status": "Resolved", "assignee_id": self.owner_id})
        self.request("PATCH", issue_path, {"status": "Closed"}, client=reviewer)
        self.assertEqual(self.request("GET", "/suite/it/tickets", client=colleague)["total"], 0)
        monitor = self.request("POST", "/suite/it/monitors", {"name": "API", "interval_seconds": 30}, status=201)
        self.assertEqual(self.owner.post(monitor["path"], json={"status": "Healthy"}).status_code, 401)
        headers = {"X-OpsTwin-Heartbeat": monitor["token"]}
        self.assertEqual(self.owner.post(monitor["path"], json={"status": "Healthy"}, headers=headers).status_code, 204)
        state = self.request("GET", "/suite/it/monitors")
        self.assertEqual(state["items"][0]["status"], "Healthy")
        self.assertNotIn("secret_hash", state["items"][0])
        self.request("POST", "/suite/it/monitors/" + monitor["id"] + "/rotate", status=200)
        self.assertEqual(self.owner.post(monitor["path"], json={"status": "Healthy"}, headers=headers).status_code, 401)
