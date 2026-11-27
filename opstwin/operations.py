"""Same-origin access to the private Finance & Approvals service."""
import base64
import hashlib
import hmac
import http.client
import json
import re
import time
from collections import OrderedDict
from html.parser import HTMLParser
from threading import Lock

from fastapi import HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import crm, platform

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

    def call(self, path, *, method="GET", body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=25)
        try:
            connection.request(method, "/api/v1/" + path, body, headers or {})
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        except (OSError, http.client.HTTPException):
            raise HTTPException(503, "Finance is temporarily unavailable.") from None
        finally:
            connection.close()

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

    def forward(self, request, db, path, body):
        write = request.method != "GET"
        with self.lock:
            with db.transaction() as tx:
                who = self.session(request, tx, for_write=write)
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

        query = request.scope.get("query_string", b"").decode("ascii")
        target = path + ("?" + query if query else "")
        status, headers, content = self.call(
            target, method=request.method, body=body or None, headers={
                "Authorization": f"Bearer {self.token(who)}", "Content-Type": "application/json",
            },
        )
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
                  "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")

        @app.get("/operations/", include_in_schema=False)
        def finance_index():
            return FileResponse(html, headers={"Content-Security-Policy": policy, "Cache-Control": "no-store"})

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

        @app.api_route("/api/operations/{path:path}", methods=["GET", "POST", "PATCH", "DELETE"],
                       include_in_schema=False)
        async def proxy(request: Request, path: str):
            if not API_PATH.fullmatch(path):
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
