import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import ValidationError

from opstwin import bootstrap, models, security
from opstwin.app import create_app
from opstwin.db import Database
from opstwin.hosted import create_hosted_app

PASSWORD = "valid demo password 48"
ORIGIN = "http://testserver"
MUTATE = {"X-OpsTwin-Request": "1", "Origin": ORIGIN}


class UnitTests(unittest.TestCase):
    def test_password_verification_and_random_salts(self):
        first = security.hash_password(PASSWORD)
        self.assertNotEqual(first, security.hash_password(PASSWORD))
        self.assertTrue(security.verify_password(PASSWORD, first))
        self.assertFalse(security.verify_password("bad password", first))
        self.assertFalse(security.verify_password(PASSWORD, None))
        self.assertNotIn(PASSWORD, first)

    def test_validate_required_fields_scope_and_decimal_money(self):
        customer = models.CustomerInput(name="  Airway  ", email="Admin@EXAMPLE.COM")
        self.assertEqual((customer.name, customer.email), ("Airway", "admin@example.com"))
        lead = models.LeadInput(title="Deal", customer=customer, amount="11.17")
        self.assertEqual(models.amount_minor(lead.amount), 1117)
        for fields in [
            {"amount": "11.001"}, {"amount": "NaN"}, {"amount": "-2"},
            {"customer_id": str(uuid4())}, {"organization_id": str(uuid4())},
        ]:
            with self.assertRaises(ValidationError):
                models.LeadInput(title="Deal", customer=customer, **fields)
        with self.assertRaises(ValidationError):
            models.FollowupInput(title="Call back", due_at="2026-12-03T14:00:00")
        with self.assertRaises(ValidationError):
            models.Workspace(organization="Office", timezone="Invalid/Timezone")
        self.assertEqual(models.timestamp(datetime.fromisoformat("2026-12-03T14:00:00+05:30")),
                         "2026-12-03T08:30:00.000000+00:00")

    def test_role_scope(self):
        salesperson = security.Identity("a", "org", "sales")
        self.assertTrue(salesperson.can("crm.assigned"))
        self.assertFalse(salesperson.can("crm.all"))
        self.assertFalse(salesperson.can("lead.assign"))
        self.assertNotIn("admin", security.ASSIGNABLE_ROLES["admin"])
        self.assertNotIn("owner", security.ASSIGNABLE_ROLES["owner"])


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        postgres = os.getenv("OPSTWIN_TEST_POSTGRES_URL")
        if postgres:
            import psycopg
            schema = "test_" + uuid4().hex
            with psycopg.connect(postgres, autocommit=True) as session:
                session.execute(f"CREATE SCHEMA {schema}")
            self.addCleanup(self.drop_schema, postgres, schema)
            uri = urlsplit(postgres)
            query = dict(parse_qsl(uri.query, keep_blank_values=True))
            query["options"] = f"-c search_path={schema}"
            self.database = urlunsplit(uri._replace(query=urlencode(query, quote_via=quote)))
        else:
            temp = tempfile.TemporaryDirectory()
            self.addCleanup(temp.cleanup)
            self.database = str(Path(temp.name) / "test.db")
        self.app = create_app(self.database, demo=False)
        self.owner = TestClient(self.app)
        self.owner.__enter__()
        self.addCleanup(self.owner.__exit__, None, None, None)
        self.profile = self.register(self.owner, "owner@example.test", "North Company")
        self.org = self.profile["workspace"]["id"]

    @staticmethod
    def drop_schema(connect_url, schema):
        import psycopg
        with psycopg.connect(connect_url, autocommit=True) as session:
            session.execute(f"DROP SCHEMA {schema} CASCADE")

    def call(self, client, method, path, body=None, org=None, expected=200):
        headers = dict(MUTATE)
        if org:
            headers["X-Workspace-ID"] = org
        response = client.request(method, "/api/v1" + path, headers=headers, json=body)
        self.assertEqual(response.status_code, expected, response.text)
        return None if expected == 204 else response.json()

    def register(self, client, email, organization):
        return self.call(client, "POST", "/auth/register", {
            "email": email, "name": email.split("@")[0].title(), "organization": organization, "password": PASSWORD,
        }, expected=201)

    def invite(self, email, role):
        result = self.call(self.owner, "POST", "/invitations", {"email": email, "role": role},
                           org=self.org, expected=201)
        return result["id"], result["join_path"].split("=", 1)[1]

    def onboard(self, email, role):
        _, secret = self.invite(email, role)
        client = TestClient(self.app)
        profile = self.call(client, "POST", "/invitations/accept",
                            {"token": secret, "name": role.title(), "password": PASSWORD})
        return client, profile

    def customer(self, **values):
        return self.call(self.owner, "POST", "/customers", {"name": "Atlas", **values}, self.org, 201)

    def create_lead(self, customer, **values):
        return self.call(self.owner, "POST", "/leads", {
            "title": "New Client Portal", "customer_id": customer["id"], "source": "Referral", "amount": "135500.12",
            **values,
        }, self.org, 201)

    def test_registration_login_logout_switch_and_request_boundary(self):
        self.assertEqual(self.profile["role"], "owner")
        self.assertEqual(self.owner.get("/api/v1/health").json(), {"status": "ok"})
        self.assertEqual(self.owner.post("/api/v1/customers", json={"name": "Denied"}).status_code, 403)
        foreign = {**MUTATE, "Origin": "https://elsewhere.example.test", "X-Workspace-ID": self.org}
        self.assertEqual(self.owner.post("/api/v1/customers", headers=foreign, json={"name": "Denied"}).status_code, 403)
        self.call(self.owner, "POST", "/customers", {"name": "Denied"}, expected=409)
        second = self.call(self.owner, "POST", "/workspaces", {"organization": "Second Company"}, self.org, 201)
        self.assertEqual(len(second["workspaces"]), 2)
        self.call(self.owner, "GET", "/dashboard", org=self.org, expected=409)
        other = second["workspace"]["id"]
        self.call(self.owner, "POST", "/workspaces/switch", {"organization_id": self.org}, other)
        self.assertEqual(self.call(self.owner, "GET", "/me")["workspace"]["id"], self.org)
        saved_cookie = self.owner.cookies.get("opstwin_session")
        self.call(self.owner, "POST", "/auth/logout", expected=204)
        invalid = TestClient(self.app)
        invalid.cookies.set("opstwin_session", saved_cookie)
        self.call(invalid, "GET", "/me", expected=401)
        self.call(self.owner, "POST", "/auth/login", {
            "email": "owner@example.test", "password": "wrong",
        }, expected=401)
        self.call(self.owner, "POST", "/auth/login", {"email": "OWNER@example.test", "password": PASSWORD})

    def test_customer_search_edit_delete_and_persistence(self):
        record = self.customer(name="Atlas_100%", industry="Consulting", email="contact@example.test")
        self.customer(name="Atlas_101", status="Active")
        self.assertEqual(self.call(self.owner, "GET", "/customers?q=atlAS&limit=1")["total"], 2)
        self.assertEqual(self.call(self.owner, "GET", "/customers?q=%25")["total"], 1)
        self.assertEqual(self.call(self.owner, "GET", "/customers?status=Active")["total"], 1)
        path = "/customers/" + record["id"]
        self.call(self.owner, "PUT", path, {"name": "Atlas updated", "contact": "Anya", "status": "Active"}, self.org)
        # Recreate the application against the same database.
        with TestClient(create_app(self.database)) as restarted:
            self.call(restarted, "POST", "/auth/login", {"email": "owner@example.test", "password": PASSWORD})
            self.assertEqual(self.call(restarted, "GET", path)["contact"], "Anya")
        self.call(self.owner, "DELETE", path, org=self.org, expected=204)
        self.call(self.owner, "GET", path, expected=404)
        self.assertEqual(self.call(self.owner, "GET", "/customers?q=updated")["total"], 0)

    def test_live_owner_bootstrap_login_and_invitation(self):
        db = Database(self.database)
        with self.assertRaises(bootstrap.BootstrapError):
            bootstrap.provision_owner(db, "short")
        self.assertTrue(bootstrap.provision_owner(db, PASSWORD))
        other_password = "second password for test"
        self.assertFalse(bootstrap.provision_owner(db, other_password))

        with TestClient(create_app(self.database, demo=False, allow_registration=False)) as live:
            self.assertEqual(self.call(live, "GET", "/config"), {"demo": False, "allow_registration": False})
            self.call(live, "POST", "/auth/demo", {}, expected=404)
            self.call(live, "POST", "/auth/register", {
                "email": "pending@example.test", "name": "Pending", "organization": "Unauthorized", "password": PASSWORD,
            }, expected=403)
            self.call(live, "POST", "/auth/login", {"email": bootstrap.ADMIN_EMAIL, "password": other_password}, expected=401)
            profile = self.call(live, "POST", "/auth/login", {"email": bootstrap.ADMIN_EMAIL, "password": PASSWORD})
            self.assertEqual(profile["role"], "owner")
            self.assertEqual(profile["workspace"]["name"], bootstrap.COMPANY_NAME)
            self.assertEqual(len(profile["workspaces"]), 1)
            org = profile["workspace"]["id"]
            self.assertNotEqual(org, self.org)
            self.assertEqual(self.call(live, "GET", "/customers")["total"], 0)
            self.call(live, "POST", "/customers", {"name": "Live customer"}, org, 201)
            invite = self.call(live, "POST", "/invitations", {"email": "invited@example.test", "role": "sales"}, org, 201)
            joined = self.call(TestClient(live.app), "POST", "/invitations/accept", {
                "token": invite["join_path"].split("=", 1)[1], "password": PASSWORD, "name": "New Sales User",
            })
            self.assertEqual(joined["workspace"]["id"], org)
            self.assertEqual(joined["role"], "sales")
        with TestClient(create_app(self.database, demo=False, allow_registration=False)) as restarted:
            self.call(restarted, "POST", "/auth/login", {"email": bootstrap.ADMIN_EMAIL, "password": PASSWORD})
            self.assertEqual(self.call(restarted, "GET", "/customers")["items"][0]["name"], "Live customer")

    @unittest.skipUnless(os.getenv("OPSTWIN_TEST_POSTGRES_URL"), "Requires a non-superuser PostgreSQL test connection")
    def test_hosted_owner_setup_and_secure_session(self):
        schema = dict(parse_qsl(urlsplit(self.database).query))["options"].split("=", 1)[1]
        origin = "https://opstwin.example.test"
        env = {"OPSTWIN_DATABASE_URL": self.database, "OPSTWIN_POSTGRES_SCHEMA": schema,
               "OPSTWIN_BOOTSTRAP_PASSWORD": PASSWORD, "OPSTWIN_ORIGIN": "", "RENDER_EXTERNAL_URL": origin}
        with patch.dict(os.environ, env):
            with TestClient(create_hosted_app(), base_url=origin) as client:
                self.assertNotIn("OPSTWIN_BOOTSTRAP_PASSWORD", os.environ)
                self.assertEqual(client.get("/api/v1/health").json(), {"status": "ok"})
                login = {"email": bootstrap.ADMIN_EMAIL, "password": PASSWORD}
                denied = client.post("/api/v1/auth/login", json=login, headers=MUTATE)
                self.assertEqual(denied.status_code, 403)
                response = client.post("/api/v1/auth/login", json=login, headers={**MUTATE, "Origin": origin})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertIn("; Secure", response.headers["Set-Cookie"])
                self.assertEqual(client.get("/api/v1/me").json()["role"], "owner")
            self.assertIsNotNone(create_hosted_app())

    def test_invitation_expiry_role_changes_and_existing_user(self):
        employee_id, invite = self.invite("employee@example.test", "sales")
        employee = TestClient(self.app)
        old = self.register(employee, "employee@example.test", "Employee Company")
        self.call(employee, "POST", "/invitations/accept", {"token": invite, "password": "wrong"}, expected=401)
        joined = self.call(employee, "POST", "/invitations/accept", {"token": invite, "password": PASSWORD})
        self.assertEqual(joined["workspace"]["id"], self.org)
        self.assertEqual(len(joined["workspaces"]), 2)
        self.call(employee, "POST", "/invitations/accept", {"token": invite, "password": PASSWORD}, expected=404)
        self.call(employee, "GET", "/team", expected=403)
        self.call(self.owner, "DELETE", f"/invitations/{employee_id}", org=self.org, expected=404)
        lead = self.create_lead(self.customer(), assigned_to=old["user"]["id"])
        self.call(self.owner, "PUT", "/team/" + old["user"]["id"],
                  {"role": "employee", "active": False}, self.org, 204)
        self.call(employee, "GET", "/me", expected=401)
        self.assertIsNone(self.call(self.owner, "GET", "/leads/" + lead["id"])["assigned_to"])
        self.call(self.owner, "PUT", "/team/" + self.profile["user"]["id"],
                  {"role": "employee", "active": False}, self.org, 403)
        key, revoked = self.invite("revoke@example.test", "employee")
        self.call(self.owner, "DELETE", f"/invitations/{key}", org=self.org, expected=204)
        self.call(employee, "POST", "/invitations/accept", {"token": revoked, "password": PASSWORD}, expected=404)
        key, expired = self.invite("expire@example.test", "employee")
        with Database(self.database).transaction(write=True) as tx:
            tx.execute("UPDATE invitations SET expires_at = ? WHERE id = ?", ("2000-01-01T00:00:00+00:00", key))
        self.call(employee, "POST", "/invitations/accept", {"token": expired, "password": PASSWORD}, expected=404)
        self.assertTrue(any(row["action"] == "Invitation accepted" for row in self.call(self.owner, "GET", "/audit")["items"]))

    def test_sales_assignment_followup_and_history(self):
        sales, profile = self.onboard("sales@example.test", "sales")
        colleague, second = self.onboard("other@example.test", "sales")
        customer = self.customer()
        lead = self.create_lead(customer, assigned_to=profile["user"]["id"])
        private = self.create_lead(customer, title="Private lead", assigned_to=second["user"]["id"])
        path = "/leads/" + lead["id"]
        follow_path = f'/records/lead/{lead["id"]}'
        self.call(sales, "GET", path)
        self.call(colleague, "GET", path, expected=404)
        self.call(sales, "PUT", path, {"title": lead["title"], "stage": "Contacted",
                                     "assigned_to": second["user"]["id"]}, self.org, 403)
        self.call(sales, "PUT", path, {"title": lead["title"], "stage": "Contacted"}, self.org)
        self.call(sales, "POST", follow_path + "/activity", {"note": "Customer asked for a demo."}, self.org, 204)
        due_at = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        reminder = self.call(sales, "POST", follow_path + "/followups",
                             {"title": "Share demo time", "kind": "Email", "due_at": due_at}, self.org, 201)
        self.assertEqual(self.call(sales, "GET", "/dashboard")["overdue"], 1)
        self.assertEqual(self.call(colleague, "GET", "/followups")["total"], 0)
        complete_path = "/followups/" + reminder["id"] + "/complete"
        self.call(colleague, "POST", complete_path, {}, self.org, 404)
        first = self.call(sales, "POST", complete_path, {"note": "Demo booked"}, self.org)
        second_completion = self.call(sales, "POST", complete_path, {"note": "Already done"}, self.org)
        self.assertEqual(first, second_completion)
        timeline = self.call(sales, "GET", follow_path + "/activity")["items"]
        self.assertEqual(sum(row["action"] == "Follow-up completed" for row in timeline), 1)
        self.assertTrue(any(row["action"] == "Lead stage changed" for row in timeline))
        account_path = f'/records/customer/{customer["id"]}/activity'
        items = self.call(sales, "GET", account_path)["items"]
        self.assertTrue(all(row["lead_id"] != private["id"] for row in items))
        self.assertEqual(self.call(sales, "GET", "/leads?stage=Open")["total"], 1)

    def test_won_project_handoff_snapshot_and_concurrent_retry(self):
        manager, profile = self.onboard("project@example.test", "project_manager")
        account = self.customer(name="Lumen", contact="Anya", phone="+91 1234567890", email="demo@example.test")
        lead = self.create_lead(account)
        path = "/leads/" + lead["id"]
        self.call(self.owner, "POST", path + "/convert", {}, self.org, 409)
        self.call(self.owner, "PUT", path, {"title": lead["title"], "stage": "Won", "amount": "135500.12"}, self.org)
        self.assertEqual(self.call(manager, "GET", "/customers")["total"], 0)
        self.assertEqual(self.call(manager, "GET", "/projects")["total"], 0)
        token = self.owner.cookies.get("opstwin_session")

        def convert_once(_):
            client = TestClient(self.app)
            client.cookies.set("opstwin_session", token)
            response = client.post("/api/v1" + path + "/convert", json={
                "manager_id": profile["user"]["id"], "description": "Panel replacement",
            }, headers={**MUTATE, "X-Workspace-ID": self.org})
            return response.status_code, response.json()

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(convert_once, range(2)))
        self.assertEqual(sorted(code for code, _ in results), [200, 201], results)
        first, second = (payload for _, payload in results)
        self.assertEqual(first["id"], second["id"])
        self.assertEqual((first["lead_id"], first["customer_id"]), (lead["id"], account["id"]))
        self.assertEqual(first["customer_contact"], "Anya")
        self.assertEqual(first["amount_minor"], 13550012)
        project_path = "/projects/" + first["id"]
        self.call(manager, "GET", project_path)
        self.call(manager, "GET", path, expected=404)
        self.call(manager, "PUT", project_path + "/manager", {"manager_id": None}, self.org, 403)
        self.call(self.owner, "PUT", path, {"title": lead["title"], "stage": "Lost"}, self.org, 409)
        self.call(self.owner, "DELETE", "/customers/" + account["id"], org=self.org, expected=204)
        retained = self.call(manager, "GET", project_path)
        self.assertEqual(retained["customer_email"], "demo@example.test")
        self.assertTrue(retained["customer_archived"])
        self.call(self.owner, "PUT", project_path + "/manager", {"manager_id": None}, self.org)
        self.call(manager, "GET", project_path, expected=404)

    def test_sales_action_queue_tracks_followups_and_handoffs(self):
        sales, profile = self.onboard("rep@example.test", "sales")
        account = self.customer()
        assigned = profile["user"]["id"]
        overdue = self.create_lead(account, title="Overdue portal", assigned_to=assigned)
        missing = self.create_lead(account, title="Needs a call", stage="Contacted")
        won = self.create_lead(account, title="Implementation", stage="Won", assigned_to=assigned)
        self.create_lead(account, title="Lost deal", stage="Lost", assigned_to=assigned)
        upcoming = self.create_lead(account, title="Scheduled call", assigned_to=assigned)
        overdue_at = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        for lead, due_at in [(overdue, overdue_at), (overdue, overdue_at), (upcoming, future)]:
            self.call(self.owner, "POST", f'/records/lead/{lead["id"]}/followups',
                      {"title": "Call customer", "due_at": due_at}, self.org, 201)

        cases = {"overdue": overdue, "missing_followup": missing, "unassigned": missing, "ready_for_handoff": won}
        queue = self.call(self.owner, "GET", "/dashboard")["lead_attention"]
        for category, expected in cases.items():
            result = self.call(self.owner, "GET", f"/leads?attention={category}")
            self.assertEqual(queue[category], 1)
            self.assertEqual([item["id"] for item in result["items"]], [expected["id"]])
        self.assertEqual(self.call(self.owner, "GET", "/leads?attention=overdue&q=implementation")["total"], 0)
        self.assertEqual(self.call(sales, "GET", "/dashboard")["lead_attention"],
                         {"overdue": 1, "missing_followup": 0, "unassigned": 0, "ready_for_handoff": 1})
        self.assertEqual(self.call(sales, "GET", "/leads?attention=missing_followup")["total"], 0)
        self.call(sales, "POST", f'/leads/{won["id"]}/convert', {}, self.org, 201)
        self.assertEqual(self.call(self.owner, "GET", "/leads?attention=ready_for_handoff")["total"], 0)
        other = TestClient(self.app)
        self.register(other, "second@example.test", "Second Company")
        self.assertFalse(any(self.call(other, "GET", "/dashboard")["lead_attention"].values()))

    def test_rescheduling_keeps_followup_and_audits_the_change(self):
        sales, profile = self.onboard("rep@example.test", "sales")
        colleague, _ = self.onboard("colleague@example.test", "sales")
        lead = self.create_lead(self.customer(), assigned_to=profile["user"]["id"])
        record_path = f'/records/lead/{lead["id"]}'
        old_due = datetime.now(timezone.utc) - timedelta(days=1)
        reminder = self.call(sales, "POST", record_path + "/followups",
                             {"title": "Call customer", "due_at": old_due.isoformat()}, self.org, 201)
        path = f'/followups/{reminder["id"]}'
        new_due = datetime.now(timezone.utc) + timedelta(days=1)
        india_due = new_due.astimezone(timezone(timedelta(hours=5, minutes=30))).isoformat()
        self.call(colleague, "GET", path, expected=404)
        self.call(colleague, "PATCH", path, {"due_at": india_due}, self.org, 404)
        self.call(sales, "PATCH", path, {"due_at": "2026-12-01T10:30:00"}, self.org, 422)
        changed = self.call(sales, "PATCH", path, {"due_at": india_due}, self.org)
        self.assertEqual(changed, {**reminder, "due_at": new_due.isoformat(timespec="microseconds")})
        self.assertEqual(self.call(sales, "GET", path), changed)
        self.assertEqual(self.call(sales, "GET", "/leads?attention=overdue")["total"], 0)
        self.assertEqual(self.call(sales, "PATCH", path, {"due_at": india_due}, self.org), changed)
        events = [event for event in self.call(sales, "GET", record_path + "/activity")["items"]
                  if event["action"] == "Follow-up rescheduled"]
        self.assertEqual(len(events), 1)
        self.assertIn(reminder["due_at"], events[0]["detail"])
        self.assertIn(changed["due_at"], events[0]["detail"])
        self.call(sales, "POST", path + "/complete", {}, self.org)
        self.call(sales, "PATCH", path, {"due_at": india_due}, self.org, 409)
        self.assertEqual(self.call(sales, "GET", "/leads?attention=missing_followup")["total"], 1)

    def test_cross_workspace_isolation_and_admin_limits(self):
        other = TestClient(self.app)
        outside = self.register(other, "outside@example.test", "South Company")
        account = self.customer(name="North Market")
        lead = self.create_lead(account, stage="Won")
        project = self.call(self.owner, "POST", f'/leads/{lead["id"]}/convert', {}, self.org, 201)
        for endpoint in [f'/customers/{account["id"]}', f'/leads/{lead["id"]}', f'/projects/{project["id"]}',
                         f'/records/customer/{account["id"]}/activity']:
            self.call(other, "GET", endpoint, expected=404)
        self.assertEqual(self.call(other, "GET", "/customers?q=North")["total"], 0)
        self.assertEqual(self.call(other, "GET", "/projects")["total"], 0)
        self.call(other, "POST", "/workspaces/switch", {"organization_id": self.org},
                  outside["workspace"]["id"], 404)
        self.call(self.owner, "POST", "/leads", {"title": "External assignment", "customer_id": account["id"],
                                                "assigned_to": outside["user"]["id"]}, self.org, 422)
        admin, _ = self.onboard("admin@example.test", "admin")
        privileged_invite, _ = self.invite("another-admin@example.test", "admin")
        self.call(admin, "DELETE", f"/invitations/{privileged_invite}", org=self.org, expected=403)
        self.call(admin, "POST", "/invitations", {"email": "person@example.test", "role": "admin"}, self.org, 403)
        self.call(admin, "PUT", "/workspace", {"organization": "Unauthorized edit"}, self.org, 403)

    @unittest.skipUnless(os.getenv("OPSTWIN_TEST_POSTGRES_URL"), "Requires a non-superuser PostgreSQL test connection")
    def test_postgres_row_policy_requires_tenant_context(self):
        record = self.customer()
        db = Database(self.database)
        with db.transaction() as tx:
            self.assertEqual(tx.scalar("SELECT COUNT(*) FROM customers"), 0)
            tx.tenant(str(uuid4()))
            self.assertIsNone(tx.one("SELECT id FROM customers WHERE id = ?", (record["id"],)))
        with db.transaction() as tx:
            tx.tenant(self.org)
            self.assertEqual(tx.scalar("SELECT COUNT(*) FROM customers"), 1)


if __name__ == "__main__":
    unittest.main()
