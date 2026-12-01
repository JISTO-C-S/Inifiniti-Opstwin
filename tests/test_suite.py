"""End-to-end API checks for the department modules."""
import base64
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit
from uuid import uuid4

from fastapi.testclient import TestClient

from opstwin.app import create_app

ROOT = "/suite/prospects"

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

    def test_growth_connector_workspace_and_receipt_contract(self):
        from opstwin.suite import growth_connector
        from fastapi import HTTPException
        from unittest.mock import MagicMock

        settings = {"OPSTWIN_GROWTH_CONNECTOR_URL": "https://gateway.example.test/deliver",
                    "OPSTWIN_GROWTH_CONNECTOR_TOKEN": "test-token",
                    "OPSTWIN_GROWTH_CONNECTOR_WORKSPACE_ID": self.org}
        with patch.dict(os.environ, settings), patch.object(growth_connector, "build_opener") as make_opener:
            with self.assertRaises(HTTPException) as denied:
                growth_connector.deliver("outreach", "example", {}, workspace_id=str(uuid4()))
            self.assertEqual(denied.exception.status_code, 503)
            make_opener.assert_not_called()
            response = MagicMock()
            make_opener.return_value.open.return_value.__enter__.return_value = response
            response.read.return_value = b'{"operation_id":"wrong","status":"Delivered","reference":"ref"}'
            with self.assertRaises(HTTPException) as invalid:
                growth_connector.deliver("outreach", "example", {}, workspace_id=self.org)
            self.assertEqual(invalid.exception.status_code, 502)
            response.read.return_value = b'{"operation_id":"example","status":"Delivered","reference":"ref"}'
            self.assertEqual(growth_connector.deliver("outreach", "example", {}, workspace_id=self.org), "ref")
            request = make_opener.return_value.open.call_args.args[0]
            self.assertEqual(request.get_header("Authorization"), "Bearer test-token")
            self.assertEqual(request.get_header("Idempotency-key"), "example")

    def test_specialist_tender_and_controlled_product_pricing(self):
        from io import BytesIO
        from zipfile import ZipFile

        base = "/suite/specialist"
        pricing, _, _ = self.invite("finance_user", "Pricing Reviewer")
        approver, approver_id, _ = self.invite("admin", "Tender Signatory")
        section, section_id, _ = self.invite("sales", "Section Writer")
        now = datetime.now(timezone.utc)
        yesterday = (now - timedelta(days=1)).date().isoformat()

        def log(path, action, data=None, client=None, status=201, revision=1, reference=None):
            return self.request("POST", path + "/log", {"action": action, "source": reference or action + " record",
                               "data": data or {}, "revision": revision}, status=status, client=client)

        def step(path, stage, status=200):
            return self.request("POST", path + "/advance", {"target": stage, "reason": "Evidence reviewed", "revision": 1},
                                status=status)

        product = {"sku": "SERVICE-1", "facts": "Approved deployment package", "cost": "350.00", "price": "500.00",
                   "discount": 10, "roadmap": "Current package", "release": "Deployment package release"}
        product_path = base + "/products/" + self.request("POST", base + "/products",
                       {"title": "Deployment package", "data": product}, status=201)["id"]
        step(product_path, "Review")
        step(product_path, "Published", 409)
        log(product_path, "Catalogue approval", client=approver)
        log(product_path, "Pricing approval", client=approver, status=409)
        log(product_path, "Pricing approval", client=pricing)
        step(product_path, "Published")
        offer = log(product_path, "Offer draft", {"target": "Region", "units": 2, "discount": 20, "scope": "Pilot"},
                    client=section)
        item = self.request("GET", product_path)
        self.assertEqual(item["offer_exceptions"][0]["data"]["total_minor"], 80000)
        self.request("POST", product_path + "/event-approval", {"event_id": offer["id"], "evidence": "Approved exception"},
                     client=pricing)
        self.request("PUT", product_path, {"revision": 1, "data": {**product, "price": "550.00"}})

        source = self.request("POST", base + "/tender-sources", {"name": "Authorised portal",
            "source_url": "https://procurement.example.test", "owner_id": self.owner_id, "review_days": 7}, status=201)["id"]
        self.assertTrue(self.request("GET", base + "/tender-sources")[0]["due"])
        self.request("POST", base + "/tender-sources/" + source + "/checked", {"evidence": "New release observed"})
        tender = base + "/tenders/" + self.request("POST", base + "/tenders", {"title": "Procurement bid", "data": {
            "reference": "BID-1", "source": source, "issued": yesterday,
            "deadline": (now + timedelta(days=2)).isoformat(), "text": "A1. The bidder must provide approved evidence.",
            "eligibility": "Required approvals satisfied", "strategy": "Delivery capacity confirmed", "authority": "Policy 8"}},
            status=201)["id"]
        self.request("POST", "/suite/workflows/rules", {"title": "Review certificate", "event": "Document submitted",
                     "action": "Route approval", "recipient_id": approver_id}, status=201)
        evidence = self.request("POST", "/suite/documents/content", {"title": "Certificate", "filename": "certificate.txt",
            "content_base64": base64.b64encode(b"Approved evidence").decode()}, status=201)["id"]
        doc_path = "/suite/documents/" + evidence
        self.request("POST", doc_path + "/versions/1/submit", {})
        self.request("POST", doc_path + "/versions/1/decision", {"decision": "Approved", "reason": "Verified"}, client=approver)
        self.request("POST", doc_path + "/shares", {"user_id": section_id})
        step(tender, "Bid review", 422)
        log(tender, "Requirement", {"clause": "A1", "requirement": "Supply approved evidence", "mandatory": "Mandatory",
            "eligible": "Confirmed", "assignee": section_id})
        self.assertEqual(self.request("GET", tender, client=section)["title"], "Procurement bid")
        step(tender, "Bid review")
        step(tender, "Drafting", 409)
        log(tender, "Bid approval", client=approver)
        step(tender, "Drafting")
        log(tender, "Response", {"clause": "A1", "draft": "See approved annexure", "document": evidence, "version": 1},
            client=section)
        log(tender, "Price line", {"code": "SERVICE-1", "quantity": 2})
        for checkpoint in ("Portal and deadline", "Forms and annexures", "Commercial and technical consistency",
                           "Signatory and submission authority"):
            log(tender, "Checklist", {"item": checkpoint})
        pack = self.request("GET", tender + "/pack")
        self.assertEqual(pack["pack"]["price_minor"], 100000)
        self.assertEqual(pack["metrics"]["bid_fit_percent"], 100)
        self.assertEqual(len(pack["requirement_candidates"]), 1)
        step(tender, "Final review")
        log(tender, "Pricing approval", client=pricing)
        log(tender, "Signatory approval", client=approver)
        step(tender, "Ready")
        archive = self.request("GET", tender + "/bundle", raw=True, client=approver)
        with ZipFile(BytesIO(archive.content)) as zip_file:
            self.assertIn("submission-pack.json", zip_file.namelist())
            annexure = next(name for name in zip_file.namelist() if name.startswith("annexures/"))
            self.assertEqual(zip_file.read(annexure), b"Approved evidence")
        log(tender, "Submission receipt", {"submitted_at": now.isoformat()}, status=403)
        log(tender, "Submission receipt", {"submitted_at": now.isoformat()}, client=approver)
        step(tender, "Submitted")
        step(tender, "Won")
        self.assertEqual(self.request("GET", base + "/tenders")["metrics"]["win_rate_percent"], 100)

    def test_specialist_customer_health_and_finance_close(self):
        base = "/suite/specialist"
        reviewer, _, _ = self.invite("finance_user", "Close Reviewer")
        today = (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date()
        yesterday = (today - timedelta(days=1)).isoformat()
        week_ago = (today - timedelta(days=7)).isoformat()
        account = self.request("POST", "/customers", {"name": "Managed account"}, status=201)
        success = self.request("POST", base + "/success", {"title": "Customer value plan", "customer_id": account["id"],
            "data": {"contract": "C-1", "goals": "Operational visibility", "onboarding": "Deploy within week",
                     "target": 80, "renewal": (today + timedelta(days=30)).isoformat(), "contract_value": "1000",
                     "forecast": "1100", "training": "Usage enablement", "proposal": "Renewal draft"}}, status=201)["id"]
        path = base + "/success/" + success

        def log(record, action, data=None, client=None, status=201, reference=None):
            return self.request("POST", record + "/log", {"action": action, "source": reference or action + " evidence",
                                "revision": 1, "data": data or {}}, client=client, status=status)

        def advance(record, stage, status=200):
            return self.request("POST", record + "/advance", {"target": stage, "reason": "Reviewed", "revision": 1}, status=status)

        advance(path, "Onboarding")
        advance(path, "Adoption", 422)
        log(path, "Milestone", {"milestone": "First value", "due": yesterday, "outcome": "Value achieved"})
        advance(path, "Adoption")
        log(path, "Usage", {"adoption": 40})
        log(path, "Support", {"theme": "Training gap", "open": 2})
        self.assertEqual(self.request("GET", path)["metrics"]["health_score"], 50)
        self.assertTrue(any(row["title"] == "Customer health risk" for row in
                            self.request("GET", "/suite/notices")["items"]))
        log(path, "Business review", {"starts": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
                                      "agenda": "Value and adoption"})
        advance(path, "Value review")
        advance(path, "Renewal")
        log(path, "Renewal outcome", {"amount": "1100"})
        advance(path, "Renewed")

        period = self.request("POST", base + "/cash", {"title": "Final accounting week",
            "data": {"start": week_ago, "end": yesterday, "opening": "2000.00", "policy": "Close policy 6"}}, status=201)["id"]
        path = base + "/cash/" + period
        statement = {"csv_data": f"reference,date,amount,direction\nBANK-A,{yesterday},100.00,In"}
        self.assertEqual(self.request("POST", path + "/bank-import", statement)["accepted"], 1)
        self.assertEqual(self.request("POST", path + "/bank-import", statement)["duplicate"], 1)
        log(path, "Bank exception", {"bank": "BANK-A", "detail": "Exception attestation"}, status=403)
        log(path, "Bank exception", {"bank": "BANK-A", "detail": "Evidence reviewed, transfer excluded"}, client=reviewer)
        log(path, "Cash forecast line", {"date": yesterday, "amount": "200.00", "direction": "Out"})
        log(path, "Cash actual", {"balance": "1750"})
        self.assertEqual(self.request("GET", path)["metrics"]["closing_cash_minor"], 180000)
        for checkpoint in ("Ledger and balances", "Reconciliation", "Receivables and payables", "Tax and accruals"):
            log(path, "Close check", {"check": checkpoint}, reference=checkpoint)
        advance(path, "Review")
        advance(path, "Closed", 409)
        log(path, "Period close approval", client=reviewer)
        advance(path, "Closed")

    def test_growth_intake_screening_and_verified_delivery(self):
        reviewer, _, _ = self.invite("sales_manager", "Growth Reviewer")
        _, assignee, _ = self.invite("sales", "Prospect Assignee")
        today = (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date().isoformat()
        profile = self.request("POST", ROOT + "/profiles", {
            "name": "Regional ICP", "industry": "Retail", "region": "Kerala", "revenue_target": "0",
            "campaign": "Warehouse growth", "exclusions": "Excluded Company", "providers": "Approved Export",
        }, status=201)["id"]
        headings = ("company,recipient,source_url,source_date,industry,region,business_role,evidence,"
                    "permission_reference,contact_allowed,contact_verified,intent_kind,intent_signal,acquisition_cost")
        line = f"Atlas Retail,buying@atlas.example,https://atlas.example/about,{today},Retail,Kerala,Operations,Company page,Opt-in 12,true,true,Public buying signal,Public tender,100"
        self.request("POST", "/suite/growth/suppression/contact", {"recipient": "sales@blocked.example", "reason": "Unsubscribed"})
        suppressed = line.replace("Atlas Retail", "Blocked").replace("buying@atlas.example", "sales@blocked.example")
        excluded = line.replace("Atlas Retail", "Excluded Company").replace("buying@atlas.example", "buyer@excluded.example")
        form = {"profile_id": profile, "request_id": str(uuid4()), "provider": "Approved Export",
                "csv_data": "\n".join([headings, line, line, suppressed, excluded])}
        self.request("POST", ROOT + "/imports", {**form, "provider": "Unapproved"}, status=422)
        accepted = self.request("POST", ROOT + "/imports", form, status=201)
        self.assertEqual([row["status"] for row in accepted["rows"]], ["Draft ready", "Duplicate", "Suppressed", "Needs evidence"])
        self.assertEqual(self.request("POST", ROOT + "/imports", form, status=201), accepted)
        path = ROOT + "/runs/" + accepted["rows"][0]["id"]
        run = self.request("GET", path)
        self.assertEqual(run["intelligence"]["intent_score"], 50)
        self.assertEqual(run["intelligence"]["fit_score"], 100)
        lead_id = self.request("POST", path + "/route", {"owner_id": assignee,
            "due_at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()})["crm_lead_id"]
        self.assertEqual(self.request("GET", "/leads/" + lead_id)["assigned_to"], assignee)
        self.request("POST", path + "/deliver", {"revision": 1}, status=409)
        updated = self.request("PUT", path + "/draft", {"revision": 1, "draft": run["draft"],
                               "sequence": "Call brief then manual review", "call_brief": "Ask about the tender on the record."})
        self.assertEqual(updated["revision"], 2)
        self.request("POST", path + "/submit", {"revision": 2})
        self.request("POST", path + "/review", {"revision": 2, "decision": "Approve", "reason": "Checked source"},
                     client=reviewer)
        with patch("opstwin.suite.growth_connector.deliver", return_value="gateway-ref-01") as gateway:
            self.request("POST", path + "/deliver", {"revision": 2})
            self.request("POST", path + "/deliver", {"revision": 2})
            gateway.assert_called_once()
            self.assertEqual(gateway.call_args.args[2]["recipient"], "buying@atlas.example")
        self.request("POST", path + "/schedule-review", {"due_at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()})
        self.request("POST", path + "/reply", {"kind": "Complaint", "evidence_reference": "Provider complaint 1"})
        metrics = self.request("GET", ROOT + "/metrics")
        self.assertEqual((metrics["verified"], metrics["qualified"], metrics["duplicates"], metrics["complaints"]), (2, 1, 1, 1))

    def test_growth_accounts_campaigns_deals_and_partners(self):
        base = "/suite/growth"
        brand, _, _ = self.invite("sales_manager", "Brand Reviewer")
        legal, _, _ = self.invite("admin", "Legal Reviewer")
        finance, _, _ = self.invite("finance_user", "Finance Reviewer")
        salesperson, _, _ = self.invite("sales", "Other Sales")
        today = (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date().isoformat()

        def create(kind, details, **links):
            return base + "/" + kind + "/" + self.request("POST", base + "/" + kind,
                {"title": "Growth review", "details": details, **links}, status=201)["id"]

        def stage(path, target, status=200, revision=1):
            return self.request("POST", path + "/advance", {"target": target, "reason": "Evidence reviewed", "revision": revision},
                                status=status)

        def log(path, action, details=None, client=None, status=201, revision=1):
            return self.request("POST", path + "/log", {"action": action, "source": "Evidence register", "observed_on": today,
                "revision": revision, "details": details or {}}, client=client, status=status)

        customer = self.request("POST", "/customers", {"name": "Anchor Retail"}, status=201)
        account = create("accounts", dict(units="Warehousing", priorities="Visibility", plan="Share case study",
                                         content="Inventory guide", strategy="Pilot meeting"), customer_id=customer["id"])
        outsider = self.enter(TestClient(self.app))
        other_org = self.register(outsider, "other-growth@example.test", "Other Growth")["workspace"]["id"]
        self.request("GET", account, client=outsider, org=other_org, status=404)
        self.request("GET", account, client=salesperson, status=404)
        self.request("GET", account, client=finance, status=403)
        stage(account, "Planned")
        stage(account, "Engaging", 422)
        role = {"unit": "Operations", "role": "Director", "certainty": "Inferred role", "relationship": "Needs research"}
        log(account, "Stakeholder", {**role, "email": "director@example.test"}, status=422)
        log(account, "Stakeholder", role)
        log(account, "Stakeholder", {**role, "certainty": "Verified contact", "email": "director@example.test"})
        stage(account, "Engaging")
        log(account, "Engagement", {"channel": "Meeting", "detail": "Pilot accepted for review", "outcome": "Meeting"})
        log(account, "Account change", {"detail": "Fleet expanded", "next_step": "Share onboarding case study"})
        self.assertEqual(self.request("GET", account)["metrics"]["buying_group_coverage_percent"], 100)
        self.assertEqual(self.request("GET", account + "/brief")["sections"][-1]["text"], "Fleet expanded")

        plan = dict(objective="Drive relevant enquiries", segment="Regional retailers", claims="Use approved facts",
                    draft="Landing page draft", seo="Warehouse discovery", nurture="One review after consent", variant="Variant B",
                    channel="Web", scheduled=today, frequency="Maximum one agreed follow-up")
        campaign = create("campaigns", plan)
        stage(campaign, "Review")
        log(campaign, "Brand approval", status=403)
        log(campaign, "Brand approval", client=brand)
        stage(campaign, "Approved", 409)
        log(campaign, "Legal approval", client=legal)
        stage(campaign, "Approved")
        self.request("PUT", campaign, {"revision": 1, "details": {**plan, "draft": "Revised landing page"}})
        stage(campaign, "Approved", 409, revision=2)
        log(campaign, "Brand approval", client=brand, revision=2)
        log(campaign, "Legal approval", client=legal, revision=2)
        stage(campaign, "Approved", revision=2)
        with patch("opstwin.suite.growth_connector.deliver", return_value="channel-post-1") as gateway:
            request = {"target": "Published", "reason": "Publish reviewed asset", "revision": 2}
            self.request("POST", campaign + "/publish", request)
            self.request("POST", campaign + "/publish", request)
            gateway.assert_called_once()
            self.assertEqual(gateway.call_args.args[2]["content"], "Revised landing page")

        lead_input = {"request_id": str(uuid4()), "company": "Copper Retail", "recipient": "contact@copper.example",
                      "permission_reference": "Form entry 16", "permission_date": today, "owner_id": self.owner_id,
                      "followup_at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()}
        lead = self.request("POST", campaign + "/enquiries", lead_input, status=201)
        self.assertEqual(self.request("POST", campaign + "/enquiries", lead_input, status=201), lead)
        log(campaign, "Performance", {"variant": "B", "traffic": 30, "enquiries": 3, "spend": "120", "sent": 0, "opt_out": 0}, revision=2)
        self.assertEqual(self.request("GET", campaign)["metrics"]["cost_per_lead_minor"], 12000)

        deal = create("deals", dict(need="Warehouse gaps", budget="Approved", authority="Confirmed", timing="By May",
            fit="Capacity confirmed", criteria="Required features", solution="Pilot scope", proposal="Approved quote draft",
            negotiation="Price floor confirmed", forecast="1500", price="1200", close=today, handoff="Delivery scope and owner"),
            lead_id=lead["lead_id"])
        for next_stage in ("Discovery", "Solution fit", "Commercial design"):
            stage(deal, next_stage)
        stage(deal, "Proposal", 409)
        log(deal, "Finance approval", client=finance)
        stage(deal, "Proposal")
        stage(deal, "Negotiation")
        log(deal, "Close actual", {"value": "1200", "cost": "800"})
        stage(deal, "Won")
        self.assertTrue(self.request("GET", "/leads/" + lead["lead_id"])["project_id"])
        self.assertEqual(self.request("GET", deal)["metrics"]["forecast_error_percent"], 25)

        partner = create("partners", dict(category="Implementation", territory="South India", fit="Certified team",
            score=80, proposition="Implementation plan", commercial="Recorded terms and commission",
            due_diligence="Completed legal checklist", onboarding="Training and enablement"))
        for next_stage in ("Assessed", "Engaged", "Due diligence"):
            stage(partner, next_stage)
        log(partner, "Legal approval", client=legal)
        log(partner, "Finance approval", client=legal, status=409)
        log(partner, "Finance approval", client=finance)
        stage(partner, "Approved")
        stage(partner, "Onboarding")
        stage(partner, "Active", 422)
        log(partner, "Enablement", {"detail": "Training completed"})
        stage(partner, "Active")
        self.request("POST", partner + "/referrals", {"lead_id": lead["lead_id"], "source": "Referral agreement",
                     "observed_on": today}, status=201)
        self.assertEqual(self.request("GET", partner)["metrics"]["won_value_minor"], 120000)
        self.request("POST", partner + "/referrals", {"lead_id": lead["lead_id"], "source": "Duplicate",
                     "observed_on": today}, status=409)

    def test_strategy_to_runtime_and_verified_outcome(self):
        strategy, runtime = "/suite/strategy", "/suite/runtime"
        manager, manager_id, _ = self.invite("department_manager", "Strategy Manager")
        staff, _, _ = self.invite("employee", "Unauthorised Staff")
        today = (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date()
        due = (today + timedelta(days=10)).isoformat()
        self.request("GET", strategy + "/objectives", client=staff, status=403)
        self.request("GET", runtime, client=staff, status=403)
        objective_id = self.request("POST", strategy + "/objectives", {
            "title": "Improve qualified conversion", "rationale": "Reduce missed follow-up",
            "owner_id": manager_id, "due_on": due,
        }, client=manager, status=201)["id"]
        objective = strategy + "/objectives/" + objective_id
        self.request("POST", objective + "/decision", {"decision": "Approve", "reason": "Proceed"}, status=409)
        self.request("POST", objective + "/evidence", {
            "category": "Opportunity", "subject": "Follow-up", "finding": "Review results from the pilot.",
            "source": "Pilot report", "reference": "https://example.test/reports/pilot", "quality": "Preliminary",
            "observed_on": today.isoformat(),
        }, client=manager, status=201)
        scenario = self.request("POST", objective + "/scenarios", {
            "title": "Pilot rollout", "assumptions": "Estimates for the first quarter",
            "investment": "2000", "expected_benefit": "4000", "people_days": 8,
        }, client=manager, status=201)["id"]
        kr = self.request("POST", objective + "/results", {
            "title": "Average follow-up days", "unit": "days", "baseline": 10, "target": 4,
        }, client=manager, status=201)["id"]
        decision = {"decision": "Approve", "reason": "Proceed with pilot", "scenario_id": scenario}
        self.request("POST", objective + "/decision", decision, client=manager, status=403)
        self.request("POST", objective + "/decision", decision)
        self.request("POST", strategy + "/results/" + kr + "/observation",
                     {"actual": 7, "source": "CRM follow-up report", "observed_on": today.isoformat()}, client=manager)
        child = self.request("POST", strategy + "/objectives", {
            "title": "Pilot rollout", "rationale": "Cascade the conversion objective",
            "owner_id": manager_id, "parent_id": objective_id, "due_on": due,
        }, client=manager, status=201)["id"]
        self.assertEqual(self.request("GET", strategy + "/objectives/" + child)["parent_id"], objective_id)
        initiative = self.request("POST", objective + "/initiatives", {
            "title": "Follow-up pilot", "owner_id": manager_id, "due_on": due,
        }, client=manager, status=201)["id"]
        form = {"request_id": str(uuid4()), "request": "Activate strategic initiative", "initiative_id": initiative}
        path = runtime + "/runs/" + self.request("POST", runtime + "/runs", form, client=manager, status=201)["id"]
        self.assertEqual(self.request("POST", runtime + "/runs", form, client=manager, status=201)["id"], form["request_id"])
        self.assertEqual(self.request("POST", path + "/advance", {"expected_steps": 0}, client=manager)["status"], "Awaiting approval")
        self.request("POST", path + "/advance", {"expected_steps": 0}, client=manager, status=409)
        self.request("POST", path + "/review", {"decision": "Approve", "reason": "Authorize pilot"}, client=manager, status=403)
        self.request("POST", path + "/review", {"decision": "Approve", "reason": "Authorize pilot"})
        self.request("POST", path + "/advance", {"expected_steps": 1}, status=403)
        self.assertEqual(self.request("POST", path + "/advance", {"expected_steps": 1}, client=manager)["status"], "Completed")
        run = self.request("GET", path, client=manager)
        self.assertEqual(run["result"]["initiative_id"], initiative)
        self.assertIn("Approved", {event["outcome"] for event in run["trace"]})
        self.request("POST", strategy + "/initiatives/" + initiative + "/outcome", {
            "outcome": "Pilot delivered", "actual_cost": "2100", "actual_benefit": "3500", "source": "Pilot closeout",
        }, client=manager)
        report = self.request("GET", objective, client=manager)
        self.assertEqual(float(report["results"][0]["progress_percent"]), 50)
        self.assertEqual(float(report["scenarios"][0]["expected_roi_percent"]), 100)
        self.assertEqual(float(report["initiatives"][0]["roi_percent"]), 66.67)
        self.assertEqual(report["initiatives"][0]["benefit_variance"], -50000)
        self.assertEqual(report["metrics"]["activation_percent"], 100)
        self.assertEqual(report["metrics"]["benefit_forecast_variance"], -50000)
        sections = self.request("GET", "/suite/workspace-overview")["sections"]
        self.assertIn("runtime", {row["route"] for row in sections})
        self.assertIn("strategy", {row["route"] for row in sections})
        activity = self.request("GET", "/audit")["items"]
        self.assertIn("Strategic initiative completed", {row["action"] for row in activity})

        alien = self.enter(TestClient(self.app))
        alien_workspace = self.register(alien, "runtime-alien@example.test", "Other company")["workspace"]["id"]
        self.request("GET", path, client=alien, org=alien_workspace, status=404)
        self.request("GET", objective, client=alien, org=alien_workspace, status=404)

    def test_runtime_budget_policy_retry_and_stop(self):
        root = "/suite/runtime"

        def new(**options):
            value = self.request("POST", root + "/runs", {
                "request_id": str(uuid4()), "request": "Collect KPI snapshot", **options,
            }, status=201)["id"]
            return root + "/runs/" + value

        small = new(step_limit=1)
        self.assertEqual(self.request("POST", small + "/advance", {"expected_steps": 0})["status"], "Budget exceeded")
        path = new()
        self.request("PUT", path + "/pause", {"paused": True})
        self.request("POST", path + "/advance", {"expected_steps": 0}, status=409)
        self.request("PUT", path + "/pause", {"paused": False})
        self.request("PUT", root + "/policy", {"enabled": False})
        self.request("POST", path + "/advance", {"expected_steps": 0}, status=409)
        self.request("PUT", root + "/policy", {"enabled": True})
        self.request("POST", path + "/advance", {"expected_steps": 0})
        with patch("opstwin.suite.runtime.command.live_metrics", side_effect=TimeoutError):
            self.assertEqual(self.request("POST", path + "/advance", {"expected_steps": 1})["status"], "Blocked")
        self.assertEqual(self.request("POST", path + "/advance", {"expected_steps": 2})["status"], "Completed")
        report = self.request("GET", path)
        self.assertEqual(report["retries"], 1)
        self.assertIn("Retryable", {event["outcome"] for event in report["trace"]})
        self.assertGreater(report["result"]["metric_count"], 0)
        self.assertTrue(all(row["as_of"] for row in report["result"]["metrics"] if row["actual"] is not None))
        stats = self.request("GET", root)["metrics"]
        self.assertEqual(stats["completion_percent"], 50)
        self.assertEqual(stats["retry_percent"], 25)
        stop = new()
        self.assertEqual(self.request("POST", stop + "/stop")["status"], "Stopped")
        self.request("POST", stop + "/advance", {"expected_steps": 0}, status=409)
        self.request("POST", root + "/runs", {"request_id": str(uuid4()), "request": "Run arbitrary tool"}, status=422)
        expired = new()
        with patch("opstwin.suite.runtime.timestamp", return_value="3000-01-01T00:00:00+00:00"):
            self.assertEqual(self.request("POST", expired + "/advance", {"expected_steps": 0})["status"], "Expired")

    def test_catalogue_registers_are_scoped_and_audited(self):
        root = "/suite/registers"
        employee, _, _ = self.invite("employee", "Catalogue Employee")
        colleague, _, _ = self.invite("employee", "Other Requester")
        hr, _, _ = self.invite("hr_manager", "Catalogue HR")
        records = self.request("GET", root)["items"]
        self.assertEqual(len(records), 16)
        self.assertNotIn("budgets", {row["id"] for row in self.request("GET", root, client=employee)["items"]})
        leave = {"title": "Annual leave", "details": {"kind": "Annual", "start": "2026-11-28", "end": "2026-11-29"}}
        entry = self.request("POST", root + "/leave", leave, client=employee, status=201)
        path = root + "/leave/" + entry["id"]
        self.request("GET", path, client=colleague, status=404)
        self.request("POST", path + "/transition", {"stage": "Approved"}, client=employee, status=403)
        self.request("POST", path + "/transition", {"stage": "Approved", "reason": "Shift coverage arranged"}, client=hr)
        approved = self.request("GET", path, client=employee)
        self.assertEqual(approved["stage"], "Approved")
        self.assertFalse(approved["can_edit"])
        self.assertEqual(approved["history"]["items"][0]["reason"], "Shift coverage arranged")
        self.assertEqual(self.request("GET", "/suite/notices", client=employee)["total"], 1)

        finance, _, _ = self.invite("finance_user", "Budget Owner")
        budget = {"title": "Operations plan", "details": {"account": "Operations", "start": "2026-11-01",
                  "end": "2026-11-30", "plan": "2000", "actual": "1800", "forecast": "2100"}}
        line = self.request("POST", root + "/budgets", budget, client=finance, status=201)
        line_path = root + "/budgets/" + line["id"]
        self.assertEqual(line["metrics"]["Actual variance"], "-200.00 INR")
        self.request("POST", line_path + "/transition", {"stage": "Submitted"}, client=finance)
        self.request("POST", line_path + "/transition", {"stage": "Approved"}, client=finance, status=403)
        self.request("POST", line_path + "/transition", {"stage": "Approved"})
        budget["details"]["plan"] = "2100"
        self.request("PUT", line_path, budget, status=409)

        other = self.enter(TestClient(self.app))
        company = self.register(other, "catalogue-other@example.test", "Team B")
        other_id = company["workspace"]["id"]
        self.request("GET", line_path, client=other, org=other_id, status=404)
        case = {"title": "Delivery complaint", "details": {"customer": self.lead()["customer_id"], "priority": "High"}}
        self.request("POST", root + "/service", case, client=other, org=other_id, status=422)
        ticket = self.request("POST", root + "/service", case, status=201)
        ticket_path = root + "/service/" + ticket["id"]
        self.request("POST", ticket_path + "/transition", {"stage": "In progress"})
        self.request("POST", ticket_path + "/transition", {"stage": "Resolved"}, status=422)
        case["details"]["resolution"] = "Delivery completed"
        self.request("PUT", ticket_path, case)
        self.request("POST", ticket_path + "/transition", {"stage": "Resolved"})
        self.assertEqual(self.request("GET", ticket_path)["stage"], "Resolved")

    def test_available_register_types_accept_records_and_reject_unknown_fields(self):
        root = "/suite/registers"
        crm_customer = self.request("POST", "/customers", {"name": "Test client"}, status=201)
        for item in self.request("GET", root)["items"]:
            defaults = {"text": "Details", "time": "09:00", "date": "2026-11-27", "money": "108.40",
                        "integer": "2", "score": "3", "email": "contact@example.test",
                        "member": self.owner_id, "customer": crm_customer["id"]}
            values = {}
            for field in item["fields"]:
                if field["required"]:
                    values[field["key"]] = field["options"][0] if field["kind"] == "select" else defaults[field["kind"]]
            if item["id"] == "shifts":
                values["end"] = "17:00"
            with self.subTest(register=item["id"]):
                path = root + "/" + item["id"]
                doc = {"title": "Test entry", "details": values}
                created = self.request("POST", path, doc, status=201)
                self.assertEqual(created["stage"], item["stages"][0])
                self.assertEqual(self.request("GET", path + "?q=entry")["total"], 1)
                self.assertEqual(self.request("GET", path + "?q=absent")["total"], 0)
                doc["details"]["unknown"] = "No"
                self.request("PUT", path + "/" + created["id"], doc, status=422)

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
        audit = self.request("GET", "/audit")
        events = {item["action"]: item for item in audit["items"]}
        self.assertIn("QA", events["Project task created"]["detail"])
        self.assertEqual(events["Project task status updated"]["actor_name"], "Assigned Worker")
        self.assertIn("Project milestone created", events)
        self.request("GET", "/audit", client=worker, status=403)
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

    def setup_prospect(self):
        self.sales, _, _ = self.invite("sales", "Prospect Operator")
        result = self.request("POST", ROOT + "/profiles", {
            "name": "Manufacturing buyers", "industry": "Manufacturing", "region": "Kerala", "revenue_target": "12000.00",
        }, status=201)
        self.profile_id = result["id"]
        self.start_input = {"profile_id": self.profile_id, "company": "Sample Parts",
                            "recipient": "sales@sampleparts.example", "request_id": str(uuid4())}
        first = self.request("POST", ROOT + "/runs", self.start_input, client=self.sales, status=201)
        self.path = ROOT + "/runs/" + first["id"]
        self.evidence = {"revision": 0, "source_url": "https://sampleparts.example/about",
                         "source_date": (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat(),
                         "industry": " manufacturing ", "region": "Kerala", "evidence": "Company page lists its facilities.",
                         "contact_allowed": True}
        return first

    def test_prospect_to_meeting(self):
        first = self.setup_prospect()
        repeated = self.request("POST", ROOT + "/runs", self.start_input, client=self.sales, status=201)
        self.assertEqual(first["id"], repeated["id"])
        self.request("POST", ROOT + "/runs", {**self.start_input, "request_id": str(uuid4())},
                     client=self.sales, status=409)
        self.request("PUT", self.path + "/evidence", {**self.evidence, "source_url": "file:///secrets"},
                     client=self.sales, status=422)
        result = self.request("PUT", self.path + "/evidence", self.evidence, client=self.sales)
        self.assertEqual(result["score"], 100)
        self.assertNotIn("contact person", result["draft"].lower())
        self.request("POST", self.path + "/sent", {"revision": 1, "delivery_reference": "sent-1"},
                     client=self.sales, status=409)
        submitted = self.request("POST", self.path + "/submit", {"revision": 1}, client=self.sales)
        repeated = self.request("POST", self.path + "/submit", {"revision": 1}, client=self.sales)
        self.assertEqual(submitted["crm_lead_id"], repeated["crm_lead_id"])
        lead = self.request("GET", "/leads/" + submitted["crm_lead_id"], client=self.sales)
        self.assertEqual(lead["stage"], "New")
        review = {"revision": 1, "decision": "Approve", "reason": "Match verified"}
        self.request("POST", self.path + "/review", review, client=self.sales, status=403)
        self.request("POST", self.path + "/review", review)
        edited = self.request("PUT", self.path + "/draft", {"revision": 1, "draft": "Discovery message"},
                              client=self.sales)
        self.assertEqual(edited["state"], "Draft ready")
        self.request("POST", self.path + "/sent", {"revision": 2, "delivery_reference": "sent-1"},
                     client=self.sales, status=409)
        self.request("POST", self.path + "/submit", {"revision": 2}, client=self.sales)
        self.request("POST", self.path + "/review", review, status=409)
        self.request("POST", self.path + "/review", {**review, "revision": 2})
        self.request("POST", self.path + "/pause", {"paused": True, "reason": "Await team"},
                     client=self.sales)
        sent = {"revision": 2, "delivery_reference": "sent-2"}
        self.request("POST", self.path + "/sent", sent, client=self.sales, status=409)
        self.request("POST", self.path + "/pause", {"paused": False, "reason": "Ready"}, client=self.sales)
        self.request("POST", self.path + "/sent", sent, client=self.sales)
        self.assertEqual(self.request("POST", self.path + "/sent", sent, client=self.sales)["state"], "Outreach sent")
        self.assertEqual(self.request("GET", "/leads/" + lead["id"], client=self.sales)["stage"], "Contacted")
        due = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        reply = {"kind": "Interested", "evidence_reference": "reply-1", "due_at": due}
        followup = self.request("POST", self.path + "/reply", reply, client=self.sales)
        self.assertEqual(followup["crm_followup_id"], self.request("POST", self.path + "/reply", reply,
                                                                  client=self.sales)["crm_followup_id"])
        booked = self.request("POST", self.path + "/meeting", {"title": "Discovery", "starts_at": due,
                              "duration_minutes": 30, "join_url": "https://meeting.example/session"}, client=self.sales)
        self.assertEqual(booked["state"], "Meeting scheduled")
        reminder = self.request("GET", "/followups/" + followup["crm_followup_id"], client=self.sales)
        self.assertTrue(reminder["completed_at"])
        history = self.request("GET", self.path)["history"]["items"]
        approval = next(item for item in history if item["action"] == "Approved")
        self.assertEqual(approval["evidence"]["draft"], "Discovery message")
        self.assertEqual(approval["evidence"]["recipient"], self.start_input["recipient"])
        self.assertTrue(approval["evidence"]["approval_hash"])

    def test_expired_approval_can_be_resubmitted(self):
        self.setup_prospect()
        self.request("PUT", self.path + "/evidence", self.evidence, client=self.sales)
        self.request("POST", self.path + "/submit", {"revision": 1}, client=self.sales)
        self.request("POST", self.path + "/review", {"revision": 1, "decision": "Approve", "reason": "Checked"})
        with patch("opstwin.suite.prospects.now", return_value=datetime.now(timezone.utc) + timedelta(hours=49)):
            sent = {"revision": 1, "delivery_reference": "expired-send"}
            self.request("POST", self.path + "/sent", sent, client=self.sales, status=409)
            run = self.request("GET", self.path, client=self.sales)
            self.assertNotIn("sent", run["actions"])
            self.assertIn("submit", run["actions"])
            self.request("POST", self.path + "/submit", {"revision": 1}, client=self.sales)
        self.request("POST", self.path + "/review", {"revision": 1, "decision": "Return", "reason": "Recheck permission"})
        self.request("POST", self.path + "/cancel", {"reason": "Prospect no longer fits"}, client=self.sales)
        run = self.request("GET", self.path, client=self.sales)
        self.assertEqual(run["state"], "Cancelled")
        self.assertIsNotNone(run["crm_lead_id"])  # Preserve already-created CRM work.

    def test_prospect_suppression_and_visibility(self):
        self.setup_prospect()
        colleague, _, _ = self.invite("sales", "Another Operator")
        self.request("GET", self.path, client=colleague, status=404)
        outsider = self.enter(TestClient(self.app))
        profile = self.register(outsider, "outside@example.test", "External workspace")
        self.request("GET", self.path, client=outsider, org=profile["workspace"]["id"], status=404)
        stale = (datetime.now(timezone.utc) - timedelta(days=101)).date().isoformat()
        result = self.request("PUT", self.path + "/evidence", {**self.evidence, "source_date": stale}, client=self.sales)
        self.assertEqual(result["state"], "Needs evidence")
        self.request("POST", self.path + "/submit", {"revision": 1}, client=self.sales, status=409)
        self.request("PUT", self.path + "/evidence", {**self.evidence, "revision": 1}, client=self.sales)
        self.request("POST", self.path + "/submit", {"revision": 2}, client=self.sales)
        changed = self.request("POST", self.path + "/opt-out", {"reason": "Original unsubscribe request"}, client=self.sales)
        self.assertEqual(changed["state"], "Suppressed")
        self.request("POST", self.path + "/review", {"revision": 2, "decision": "Approve", "reason": "Review"}, status=409)
        self.request("POST", ROOT + "/runs", {**self.start_input, "request_id": str(uuid4()), "company": "Different name"},
                     client=colleague, status=409)


    def test_command_centre_tracks_kpis_and_approved_actions(self):
        worker, employee_id, _ = self.invite("employee", "Action Assignee")
        approver, _, _ = self.invite("admin", "Independent Admin")
        driver = "/suite/command"
        report = self.request("GET", driver + "/dashboard?days=1")
        self.assertEqual(next(row for row in report["metrics"] if row["key"] == "receivables")["status"], "Unavailable")
        self.request("GET", driver + "/dashboard", client=worker, status=403)
        self.request("PUT", driver + "/target", {"metric": "employees", "goal": "1.5", "tolerance": 0}, status=422)
        self.request("PUT", driver + "/target", {"metric": "employees", "goal": 1, "tolerance": 0})
        self.request("POST", driver + "/collect")
        self.request("POST", driver + "/collect")
        report = self.request("GET", driver + "/dashboard")
        self.assertEqual(len(report["exceptions"]), 1)
        self.assertEqual(report["sample_count"], 1)
        self.assertEqual(report["exceptions"][0]["actual"], 0)
        response = self.request("POST", driver + "/ask", {"question": "How many active employees?"})
        self.assertEqual(response["sources"][0]["source"], "HR employee register")
        self.assertIn("actual minus target -1", response["answer"])
        draft = self.request("POST", driver + "/ask", {"question": "Draft an action to review staffing"})
        self.assertEqual(draft["suggested_title"], "review staffing")
        self.assertEqual(self.request("GET", driver + "/actions")["total"], 0)

        on = (datetime.now(timezone.utc) + timedelta(days=2)).date().isoformat()
        form = {"request_id": str(uuid4()), "title": "Review staffing", "assignee_id": employee_id, "due_on": on,
                "priority": "High", "exception_id": report["exceptions"][0]["id"]}
        action = self.request("POST", driver + "/actions", form, status=201)
        self.assertEqual(self.request("POST", driver + "/actions", form, status=201), action)
        self.assertEqual(self.request("GET", driver + "/actions", client=worker)["total"], 0)
        path = driver + "/actions/" + action["id"]
        self.request("POST", path + "/review", {"decision": "Approve", "reason": "Clear owner"},
                     status=403)
        self.request("POST", path + "/review", {"decision": "Approve", "reason": "Clear owner"},
                     client=approver)
        self.assertEqual(self.request("GET", driver + "/actions", client=worker)["items"][0]["status"], "Assigned")
        self.request("POST", path + "/remind")
        self.request("POST", path + "/remind")
        notice_count = self.request("GET", "/suite/notices", client=worker)["total"]
        runtime = "/suite/runtime/runs"
        run_id = self.request("POST", runtime, {"request_id": str(uuid4()), "request": "Remind assignee",
                                                 "action_id": action["id"]}, status=201)["id"]
        self.request("POST", runtime + "/" + run_id + "/advance", {"expected_steps": 0})
        self.request("POST", runtime + "/" + run_id + "/advance", {"expected_steps": 1})
        self.assertEqual(self.request("GET", runtime + "/" + run_id)["result"]["action_id"], action["id"])
        self.assertEqual(self.request("GET", "/suite/notices", client=worker)["total"], notice_count)
        second = self.request("POST", driver + "/actions", {**form, "request_id": str(uuid4()), "title": "Update roster"}, status=201)
        self.request("POST", driver + "/actions/" + second["id"] + "/review", {"decision": "Approve", "reason": "Ready"},
                     client=approver)
        self.assertEqual(len(self.request("GET", driver + "/dashboard")["conflicts"]), 1)
        self.request("POST", path + "/complete", {"outcome": "New employee confirmed"}, client=worker)
        self.request("PUT", driver + "/target", {"metric": "employees", "goal": 0, "tolerance": 0})
        self.request("POST", driver + "/collect")
        latest = self.request("GET", driver + "/dashboard")
        self.assertEqual(latest["exceptions"], [])
        self.assertEqual(latest["score"]["closure_percent"], 50)
        self.assertIsNotNone(latest["score"]["exception_resolution_minutes"])
