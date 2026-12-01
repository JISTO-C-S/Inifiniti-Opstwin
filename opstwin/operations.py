"""Same-origin access to the private Finance & Approvals service."""
import base64
import hashlib
import hmac
import http.client
import json
import re
import time
from collections import OrderedDict
from datetime import date, datetime
from html.parser import HTMLParser
from threading import Lock
from uuid import UUID

from fastapi import HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import crm, platform
from .models import Form, timestamp
from .suite.sales import ORDER_FROM
from .suite.shared import Slice

ROLE_MAP = {
    "owner": "COMPANY_OWNER",
    "admin": "COMPANY_ADMIN",
    "finance_user": "FINANCE_USER",
    "department_manager": "DEPARTMENT_MANAGER",
    "project_manager": "PROJECT_MANAGER",
    "sales_manager": "EMPLOYEE",
    "sales": "EMPLOYEE",
    "hr_manager": "EMPLOYEE",
    "inventory_manager": "EMPLOYEE",
    "it_manager": "EMPLOYEE",
    "employee": "EMPLOYEE",
}
CROSS_PROJECT_ROLES = {"owner", "admin", "finance_user", "department_manager"}
API_PATH = re.compile(r"(?:finance|approvals|dashboard|notifications)(?:/[a-zA-Z0-9-]+)*\Z")
PROJECT_WRITES = {"finance/invoices", "finance/quotes", "finance/vendor-bills", "finance/expenses"}
BODY_LIMIT = 256 * 1024
INVOICE_ROLES = {"owner", "admin", "finance_user"}
FINANCE_SECTIONS = {"quotes", "invoices", "vendor-bills", "ledger", "expenses", "approvals", "notifications"}
ORDER_INVOICE_PATH = "finance/invoices/from-sales-order"
BILLABLE_ORDER = "o.status IN ('Confirmed', 'Fulfilled') AND o.total_minor > 0"


class OrderInvoice(Form):
    due_on: date


class InlineScripts(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.inline = False
        self.hashes = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.inline = "src" not in dict(attrs)

    def handle_endtag(self, tag):
        if tag == "script":
            self.inline = False

    def handle_data(self, text):
        if self.inline:
            digest = base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()
            self.hashes.append(f"'sha256-{digest}'")


def snapshot(tx, who):
    workspace = platform.organization(tx, who)
    members = tx.all(
        """SELECT u.id, u.email, u.name AS "fullName", m.role, m.active
           FROM memberships m JOIN users u ON u.id = m.user_id
           WHERE m.organization_id = ? ORDER BY u.id""",
        (who.organization_id,),
    )
    for member in members:
        member["role"] = ROLE_MAP[member["role"]]
        member["active"] = bool(member["active"])

    projects = tx.all(
        """SELECT id, name, customer_name AS "clientName", currency, manager_id AS "managerId"
           FROM projects WHERE organization_id = ? ORDER BY id""", (who.organization_id,),
    )
    return {"workspace": workspace, "members": members, "projects": projects}


def project_options(tx, who, query="", limit=50):
    scope, params = ("1 = 1", ()) if who.role in CROSS_PROJECT_ROLES else crm.project_scope(who)
    return tx.all(
        f"""SELECT p.id, p.name, p.customer_name AS "clientName", p.customer_email AS "clientEmail"
            {crm.PROJECT_FROM} WHERE p.organization_id = ? AND {scope}
            AND (LOWER(p.name) LIKE ? ESCAPE '!' OR LOWER(p.customer_name) LIKE ? ESCAPE '!')
            ORDER BY p.name, p.id LIMIT ?""",
        (who.organization_id, *params, crm.escaped_search(query), crm.escaped_search(query), limit),
    )


def permits_project(tx, who, project_id):
    scope, params = ("1 = 1", ()) if who.role in CROSS_PROJECT_ROLES else crm.project_scope(who)
    return tx.one(
        f"SELECT p.id {crm.PROJECT_FROM} WHERE p.organization_id = ? AND p.id = ? AND {scope}",
        (who.organization_id, project_id, *params),
    ) is not None


class FinanceBridge:
    def __init__(self, port, secret, web):
        self.port = port
        self.secret = secret
        self.web = web
        self.lock = Lock()
        self.synced = OrderedDict()

    def call(self, path, *, method="GET", body=None, headers=None, timeout=25):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            connection.request(method, "/api/v1/" + path, body, headers or {})
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        except (OSError, http.client.HTTPException):
            raise HTTPException(503, "Finance is temporarily unavailable.") from None
        finally:
            connection.close()

    def audit_page(self, who, limit, offset):
        crm.require(who.can("audit.read"))
        status, _, content = self.call(
            f"bridge/audit/{who.organization_id}?limit={limit}&offset={offset}",
            headers={"X-OpsTwin-Bridge": self.secret}, timeout=5,
        )
        if status != 200:
            raise HTTPException(503, "Finance activity is temporarily unavailable.")
        try:
            data = json.loads(content)
            for row in data["items"]:
                row["created_at"] = timestamp(datetime.fromisoformat(row["created_at"].replace("Z", "+00:00")))
        except (KeyError, TypeError, ValueError, AttributeError):
            raise HTTPException(503, "Finance activity is temporarily unavailable.") from None
        return data

    def token(self, who):
        def encoded(value):
            return base64.urlsafe_b64encode(value).rstrip(b"=")
        header = encoded(b'{"alg":"HS256","typ":"JWT"}')
        payload = encoded(json.dumps({
            "sub": who.user_id, "tenantId": who.organization_id, "role": ROLE_MAP[who.role],
            "iss": "opstwin-core", "aud": "opstwin-finance", "exp": int(time.time()) + 60,
        }).encode())
        message = header + b"." + payload
        signature = encoded(hmac.digest(self.secret.encode(), message, "sha256"))
        return (message + b"." + signature).decode()

    def session(self, request, tx, *, for_write=False):
        who = platform.read_session(tx, request.cookies.get(platform.COOKIE))
        claimed = request.headers.get("X-Workspace-ID")
        if (for_write or claimed) and claimed != who.organization_id:
            raise HTTPException(409, "Workspace has changed. Return to CRM and reopen Finance.")
        tx.tenant(who.organization_id)
        return who

    def sync_snapshot(self, who, payload):
        digest = hashlib.sha256(payload).digest()
        if self.synced.get(who.organization_id) != digest:
            status, _, _ = self.call("bridge/sync", method="POST", body=payload, headers={
                "Content-Type": "application/json", "X-OpsTwin-Bridge": self.secret,
            })
            if status != 204:
                raise HTTPException(503, "Could not synchronize the Finance workspace.")
            self.synced[who.organization_id] = digest
            self.synced.move_to_end(who.organization_id)
            if len(self.synced) > 256:
                self.synced.popitem(last=False)

    def command_metrics(self, tx, who):
        with self.lock:
            payload = json.dumps(snapshot(tx, who), separators=(",", ":")).encode()
            self.sync_snapshot(who, payload)
        status, _, content = self.call("dashboard/summary", headers={"Authorization": f"Bearer {self.token(who)}"}, timeout=5)
        if status != 200:
            raise HTTPException(503, "Finance metrics are temporarily unavailable.")
        return json.loads(content)

    def specialist_request(self, tx, who, path, body=None):
        crm.require(who.role in {"owner", "admin", "finance_user"})
        with self.lock:
            payload = json.dumps(snapshot(tx, who), separators=(",", ":")).encode()
            self.sync_snapshot(who, payload)
        headers = {"Authorization": f"Bearer {self.token(who)}", "Content-Type": "application/json"}
        if body is not None:
            headers["X-OpsTwin-Bridge"] = self.secret
        status, _, data = self.call(path, method="POST" if body is not None else "GET",
                                    body=json.dumps(body).encode() if body is not None else None,
                                    headers=headers, timeout=8)
        if status >= 500:
            raise HTTPException(503, "The Finance service did not confirm the operation.")
        if status not in (200, 201):
            raise HTTPException(status, "Finance could not validate the selected record or journal.")
        return json.loads(data)

    def forward(self, request, db, path, body, *, order_id=None, due_on=None):
        write = request.method != "GET"
        with self.lock:
            with db.transaction() as tx:
                who = self.session(request, tx, for_write=write)
                if order_id is not None:
                    crm.require(who.role in INVOICE_ROLES)
                    order = crm.found(tx.one(
                        f"""SELECT o.*, c.name AS customer_name, c.email AS customer_email, p.id AS project_id
                            {ORDER_FROM} WHERE o.organization_id = ? AND o.id = ? AND {BILLABLE_ORDER}""",
                        (who.organization_id, str(order_id))), "Confirmed sales order")
                    whole, cents = divmod(order["total_minor"], 100)
                    invoice = {
                        "sourceSalesOrderId": order["id"], "invoiceNumber": f"SO-{order['id']}",
                        "clientName": order["customer_name"], "dueDate": due_on.isoformat(),
                        "currency": order["currency"], "notes": f"Sales order {order['order_number']}",
                        "items": [{"description": f"Sales order {order['order_number']}",
                                   "quantity": "1", "unitPrice": f"{whole}.{cents:02d}", "taxRatePercent": "0"}],
                    }
                    if order["customer_email"]:
                        invoice["clientEmail"] = order["customer_email"]
                    if order["project_id"]:
                        invoice["projectId"] = order["project_id"]
                    body = json.dumps(invoice).encode()
                if request.method == "POST" and path in PROJECT_WRITES and body:
                    try:
                        form = json.loads(body)
                    except (ValueError, UnicodeDecodeError):
                        raise HTTPException(400, "Send a valid JSON request.") from None
                    if isinstance(form, dict) and form.get("projectId"):
                        project_id = form["projectId"]
                        if not isinstance(project_id, str) or not permits_project(tx, who, project_id):
                            raise HTTPException(404, "The selected project is unavailable in this workspace.")
                payload = json.dumps(snapshot(tx, who), separators=(",", ":")).encode()

            self.sync_snapshot(who, payload)

        query = "" if order_id is not None else request.scope.get("query_string", b"").decode("ascii")
        target = path + ("?" + query if query else "")
        auth = {"Authorization": f"Bearer {self.token(who)}", "Content-Type": "application/json"}
        if order_id is not None:
            auth["X-OpsTwin-Bridge"] = self.secret
        status, headers, content = self.call(target, method=request.method, body=body or None, headers=auth)
        outgoing = {key: value for key, value in headers.items()
                    if key.lower() in {"content-type", "content-disposition"}}
        return Response(content, status_code=status, headers=outgoing)

    def mount(self, app, db):
        html = self.web / "index.html"
        parser = InlineScripts()
        parser.feed(html.read_text(encoding="utf-8"))
        inline = " ".join(parser.hashes)
        policy = (f"default-src 'none'; script-src 'self' {inline}; style-src 'self'; "
                  "style-src-attr 'unsafe-inline'; img-src 'self' data:; font-src 'self'; "
                  "connect-src 'self'; base-uri 'none'; frame-ancestors 'self'; form-action 'self'")

        @app.get("/operations/", include_in_schema=False)
        def finance_legacy(tab: str = ""):
            view = f"finance-{tab}" if tab in FINANCE_SECTIONS else "overview"
            return RedirectResponse(f"/#{view}", status_code=302, headers={"Cache-Control": "no-store"})

        @app.get("/operations/content/", include_in_schema=False)
        def finance_content():
            return FileResponse(html, headers={
                "Content-Security-Policy": policy, "Cache-Control": "no-store", "X-Frame-Options": "SAMEORIGIN",
            })

        @app.get("/api/operations/session", include_in_schema=False)
        def finance_session(request: Request):
            with db.transaction() as tx:
                who = self.session(request, tx)
                profile = platform.profile(tx, who)
                return {
                    "id": who.user_id, "email": profile["user"]["email"], "fullName": profile["user"]["name"],
                    "role": ROLE_MAP[who.role], "tenantId": who.organization_id,
                    "tenantName": profile["workspace"]["name"], "defaultCurrency": profile["workspace"]["currency"],
                }

        @app.get("/api/operations/project-options", include_in_schema=False)
        def finance_projects(request: Request, q: str = ""):
            with db.transaction() as tx:
                who = self.session(request, tx)
                return {"items": project_options(tx, who, q[:160])}

        @app.get("/api/operations/sales-orders", include_in_schema=False)
        def billable_orders(request: Request, q: str = "", offset: Slice = 0):
            with db.transaction() as tx:
                who = self.session(request, tx)
                crm.require(who.role in INVOICE_ROLES)
                match = crm.escaped_search(q[:160])
                return crm.page(
                    tx, "o.id, o.order_number, o.total_minor, o.currency, c.name AS customer_name",
                    ORDER_FROM, f"""o.organization_id = ? AND {BILLABLE_ORDER}
                      AND (LOWER(o.order_number) LIKE ? ESCAPE '!' OR LOWER(c.name) LIKE ? ESCAPE '!')""",
                    (who.organization_id, match, match), "o.confirmed_at DESC, o.id", 30, offset,
                )

        @app.post("/api/operations/sales-orders/{order_id}/invoice", include_in_schema=False)
        def invoice_sales_order(request: Request, order_id: UUID, form: OrderInvoice):
            return self.forward(request, db, ORDER_INVOICE_PATH, None, order_id=order_id, due_on=form.due_on)

        @app.api_route("/api/operations/{path:path}", methods=["GET", "POST", "PATCH", "DELETE"],
                       include_in_schema=False)
        async def proxy(request: Request, path: str):
            if path == ORDER_INVOICE_PATH or not API_PATH.fullmatch(path):
                raise HTTPException(404, "Finance route not found.")
            if any(byte < 33 or byte > 126 for byte in request.scope.get("query_string", b"")):
                raise HTTPException(400, "Use a URL-encoded query string.")
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > BODY_LIMIT:
                    raise HTTPException(413, "The request is too large.")
            return await run_in_threadpool(self.forward, request, db, path, bytes(body))

        app.mount("/operations", StaticFiles(directory=self.web, html=True), name="finance_ui")
