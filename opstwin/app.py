"""FastAPI entry point and versioned HTTP API."""
import os
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import APIKeyCookie
from fastapi.staticfiles import StaticFiles

from . import audit as activity_log
from . import crm, dashboard, models, platform, suite
from . import responses as schema
from .db import Database
from .security import Identity
from .suite.documents import JSON_LIMIT
from .suite.workflow import convert_project

STATIC = Path(__file__).with_name("static")
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=2_147_483_647)]
Search = Annotated[str, Query(max_length=160)]
State = Literal["Open", "Overdue", "Completed"]


class AuthLimits:
    def __init__(self):
        self.lock = Lock()
        self.buckets = OrderedDict()

    def check(self, request, action, limit=16):
        key = (request.client.host if request.client else "unknown", action)
        now = time.monotonic()
        with self.lock:
            while self.buckets and next(iter(self.buckets.values()))[0] <= now:
                self.buckets.popitem(last=False)
            expires, count = self.buckets.get(key, (now + 300, 0))
            if count >= limit:
                raise HTTPException(429, "Too many attempts. Try again in a few minutes.",
                                    headers={"Retry-After": str(max(1, int(expires - now)))})
            if key not in self.buckets and len(self.buckets) >= 10_000:
                self.buckets.popitem(last=False)
            self.buckets[key] = (expires, count + 1)


def create_app(database_url=None, demo=None, *, allow_registration=None, origin=None, secure_cookie=None, finance=None):
    db = Database(database_url)
    demo = os.environ.get("OPSTWIN_DEMO") == "1" if demo is None else demo
    if allow_registration is None:
        allow_registration = os.environ.get("OPSTWIN_ALLOW_REGISTRATION", "1") == "1"
    secure = os.environ.get("OPSTWIN_SECURE_COOKIE") == "1" if secure_cookie is None else secure_cookie
    configured_origin = origin or os.environ.get("OPSTWIN_ORIGIN")
    limiter = AuthLimits()

    @asynccontextmanager
    async def lifespan(_app):
        db.migrate()
        yield

    app = FastAPI(title="Infiniti OpsTwin", version="1.8.0",
                  description="Cookie-authenticated workspace, CRM and business operations API.",
                  lifespan=lifespan, docs_url=None, redoc_url=None)
    api = APIRouter(prefix="/api/v1", responses={
        422: {"description": "Input validation failed", "model": schema.InputError},
    })

    @app.middleware("http")
    async def protect(request, call_next):
        if request.url.path.startswith("/api/") and request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            expected = configured_origin or f"{request.url.scheme}://{request.url.netloc}"
            heartbeat = request.method == "POST" and request.url.path.startswith("/api/v1/suite/it/heartbeat/")
            if not heartbeat and (request.headers.get("x-opstwin-request") != "1" or (origin and origin != expected)):
                return JSONResponse({"detail": "Request must come from the application origin."}, 403)
            length = request.headers.get("content-length")
            limit = 262144 if request.url.path.startswith("/api/operations/") else 32768
            if request.url.path == "/api/v1/suite/documents/content":
                limit = JSON_LIMIT
            if length and length.isdigit() and int(length) > limit:
                return JSONResponse({"detail": "Request is too large."}, 413)
        response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; "
                                    "img-src 'self' data:; font-src 'self'; connect-src 'self'; base-uri 'none'; "
                                    "frame-ancestors 'none'; form-action 'self'")
        response.headers.update({
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        })
        response.headers.setdefault("X-Frame-Options", "DENY")
        if request.url.path.startswith("/api/") or request.url.path == "/":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request, exc):
        errors = [{"field": ".".join(map(str, error["loc"])), "message": error["msg"]}
                  for error in exc.errors()]
        return JSONResponse({"detail": errors[0]["message"], "errors": errors}, 422)

    @app.exception_handler(db.integrity_errors[0])
    async def integrity_error(_request, _exc):
        return JSONResponse({"detail": "The change conflicts with an existing record. Refresh and retry."}, 409)

    def open_session(response, tx, who, previous):
        platform.close_session(tx, previous)
        value = platform.new_session(tx, who)
        response.set_cookie(platform.COOKIE, value, httponly=True, secure=secure,
                            samesite="lax", max_age=platform.SESSION_HOURS * 3600)
        return platform.profile(tx, who)

    session_cookie = APIKeyCookie(name=platform.COOKIE, scheme_name="WorkspaceSession", auto_error=False)

    def context(
        request: Request,
        value: Annotated[str | None, Depends(session_cookie)],
        workspace_id: Annotated[str | None, Header(alias="X-Workspace-ID")] = None,
    ):
        write = request.method not in ("GET", "HEAD") and request.url.path != "/api/v1/suite/assistant"
        with db.transaction(write=write) as tx:
            who = platform.read_session(tx, value)
            if (write or workspace_id) and workspace_id != who.organization_id:
                raise HTTPException(409, "Workspace has changed. Refresh before continuing.")
            tx.tenant(who.organization_id, lock=write)
            if write:
                who = platform.read_session(tx, value)
            yield tx, who

    Auth = Annotated[tuple, Depends(context, scope="function")]

    @api.get("/config", tags=["Public"])
    def config():
        result = {"demo": demo, "allow_registration": allow_registration}
        if finance:
            result["finance"] = True
        return result

    @api.get("/health", tags=["Public"])
    def health():
        with db.transaction() as tx:
            tx.execute("SELECT 1")
        return {"status": "ok"}

    @api.post("/auth/register", response_model=schema.Profile, status_code=201, tags=["Identity"])
    def register(form: models.Registration, request: Request, response: Response):
        if not allow_registration:
            raise HTTPException(403, "New accounts require a workspace invitation.")
        limiter.check(request, "register", 8)
        with db.transaction(write=True) as tx:
            if tx.one("SELECT id FROM users WHERE email = ?", (form.email,)):
                raise HTTPException(409, "An account with this email already exists. Sign in to create a workspace.")
            user_id = platform.create_user(tx, form.name, form.email, form.password)
            who = platform.create_workspace(tx, user_id, form.organization, form.timezone, form.currency)
            return open_session(response, tx, who, request.cookies.get(platform.COOKIE))

    @api.post("/auth/login", response_model=schema.Profile, tags=["Identity"])
    def login(form: models.Credentials, request: Request, response: Response):
        limiter.check(request, "login")
        with db.transaction() as tx:
            user_id = platform.credentials(tx, form.email, form.password)
        with db.transaction(write=True) as tx:
            workspaces = platform.memberships(tx, user_id)
            if not workspaces:
                raise HTTPException(403, "Your account has no active workspace memberships.")
            current = workspaces[0]
            tx.tenant(current["id"], lock=True)
            current = next((m for m in platform.memberships(tx, user_id) if m["id"] == current["id"]), None)
            if current is None:
                raise HTTPException(409, "Workspace membership changed. Sign in again.")
            who = Identity(user_id, current["id"], current["role"])
            crm.activity(tx, who, "Signed in")
            return open_session(response, tx, who, request.cookies.get(platform.COOKIE))

    @api.post("/auth/logout", status_code=204, tags=["Identity"])
    def logout(request: Request, response: Response):
        with db.transaction(write=True) as tx:
            platform.close_session(tx, request.cookies.get(platform.COOKIE))
        response.delete_cookie(platform.COOKIE, httponly=True, secure=secure, samesite="lax")

    @api.get("/me", response_model=schema.Profile, tags=["Identity"])
    def me(auth: Auth):
        return platform.profile(*auth)

    @api.post("/workspaces", response_model=schema.Profile, status_code=201, tags=["Workspaces"])
    def add_workspace(form: models.Workspace, auth: Auth, request: Request, response: Response):
        tx, current = auth
        who = platform.create_workspace(tx, current.user_id, form.organization, form.timezone, form.currency)
        return open_session(response, tx, who, request.cookies.get(platform.COOKIE))

    @api.post("/workspaces/switch", response_model=schema.Profile, tags=["Workspaces"])
    def switch(form: models.Switch, auth: Auth, request: Request, response: Response):
        tx, current = auth
        key = str(form.organization_id)
        member = tx.one("SELECT role FROM memberships WHERE user_id = ? AND organization_id = ? AND active = 1",
                        (current.user_id, key))
        crm.found(member, "Workspace")
        who = Identity(current.user_id, key, member["role"])
        return open_session(response, tx, who, request.cookies.get(platform.COOKIE))

    @api.put("/workspace", response_model=schema.Profile, tags=["Workspaces"])
    def update_workspace(form: models.Workspace, auth: Auth):
        tx, who = auth
        crm.require(who.can("workspace.manage"))
        tx.execute("UPDATE organizations SET name = ?, timezone = ?, currency = ? WHERE id = ?",
                   (form.organization, form.timezone, form.currency, who.organization_id))
        crm.activity(tx, who, "Workspace settings updated", form.organization)
        return platform.profile(tx, who)

    @api.get("/team", response_model=schema.Team, tags=["Team"])
    def get_team(auth: Auth, limit: Limit = 25, offset: Offset = 0):
        tx, who = auth
        crm.require(who.can("team.read"))
        return platform.team(tx, who, limit, offset)

    @api.get("/team/assignees", response_model=schema.Assignees, tags=["Team"])
    def assignees(auth: Auth, purpose: Literal["sales", "project"] = "sales", q: Search = "",
                  current_id: UUID | None = None):
        tx, who = auth
        crm.require(who.can("crm.write"))
        return {"items": platform.assignment_choices(tx, who, purpose, q, current_id)}

    @api.put("/team/{user_id}", status_code=204, tags=["Team"])
    def change_member(user_id: UUID, form: models.MemberUpdate, auth: Auth):
        tx, who = auth
        crm.require(who.can("team.manage"))
        platform.change_member(tx, who, user_id, form)

    @api.post("/invitations", response_model=schema.NewInvitation, status_code=201, tags=["Team"])
    def invite(form: models.Invite, auth: Auth):
        tx, who = auth
        crm.require(who.can("team.manage"))
        return platform.issue_invite(tx, who, form)

    @api.delete("/invitations/{invite_id}", status_code=204, tags=["Team"])
    def revoke(invite_id: UUID, auth: Auth):
        tx, who = auth
        crm.require(who.can("team.manage"))
        platform.revoke_invite(tx, who, invite_id)

    @api.post("/invitations/accept", response_model=schema.Profile, tags=["Identity"])
    def accept(form: models.AcceptInvite, request: Request, response: Response):
        limiter.check(request, "invitation")
        with db.transaction(write=True) as tx:
            who = platform.accept_invite(tx, form)
            return open_session(response, tx, who, request.cookies.get(platform.COOKIE))

    @api.get("/audit", response_model=schema.AuditPage, tags=["Workspaces"])
    def audit(auth: Auth, limit: Limit = 25, offset: Offset = 0):
        tx, who = auth
        crm.require(who.can("audit.read"))
        return activity_log.workspace_activity(tx, who, finance, limit, offset)

    @api.get("/dashboard", response_model=schema.Dashboard, tags=["CRM"])
    def overview(auth: Auth):
        tx, who = auth
        return dashboard.summary(tx, who, platform.organization(tx, who)["currency"])

    @api.get("/customers", response_model=schema.Page[schema.Customer], tags=["Customers"])
    def list_customers(auth: Auth, q: Search = "", status: models.CustomerStatus | None = None,
                       limit: Limit = 25, offset: Offset = 0):
        return crm.customers(*auth, q, status, limit, offset)

    @api.post("/customers", response_model=schema.Customer, status_code=201, tags=["Customers"])
    def add_customer(form: models.CustomerInput, auth: Auth):
        return crm.create_customer(*auth, form)

    @api.get("/customers/{customer_id}", response_model=schema.Customer, tags=["Customers"])
    def get_customer(customer_id: UUID, auth: Auth):
        return crm.customer(*auth, customer_id)

    @api.put("/customers/{customer_id}", response_model=schema.Customer, tags=["Customers"])
    def edit_customer(customer_id: UUID, form: models.CustomerInput, auth: Auth):
        return crm.update_customer(*auth, customer_id, form)

    @api.delete("/customers/{customer_id}", status_code=204, tags=["Customers"])
    def delete_customer(customer_id: UUID, auth: Auth):
        crm.archive_customer(*auth, customer_id)

    @api.get("/leads", response_model=schema.Page[schema.Lead], tags=["Leads"])
    def list_leads(auth: Auth, q: Search = "", stage: models.Stage | Literal["Open"] | None = None,
                   assignee: UUID | Literal["unassigned"] | None = None, limit: Limit = 25, offset: Offset = 0,
                   attention: models.LeadAttention | None = None):
        return crm.leads(*auth, q, stage, assignee, limit, offset, attention=attention)

    @api.post("/leads", response_model=schema.Lead, status_code=201, tags=["Leads"])
    def add_lead(form: models.LeadInput, auth: Auth):
        tx, who = auth
        return crm.create_lead(tx, who, form, platform.organization(tx, who)["currency"])

    @api.get("/leads/{lead_id}", response_model=schema.Lead, tags=["Leads"])
    def get_lead(lead_id: UUID, auth: Auth):
        return crm.lead(*auth, lead_id)

    @api.put("/leads/{lead_id}", response_model=schema.Lead, tags=["Leads"])
    def edit_lead(lead_id: UUID, form: models.LeadUpdate, auth: Auth):
        return crm.update_lead(*auth, lead_id, form)

    @api.delete("/leads/{lead_id}", status_code=204, tags=["Leads"])
    def delete_lead(lead_id: UUID, auth: Auth):
        crm.archive_lead(*auth, lead_id)

    def record(auth, kind, key):
        return {"lead": crm.lead, "customer": crm.customer}[kind](*auth, key)

    def relation(kind, item):
        return (item["customer_id"], item["id"]) if kind == "lead" else (item["id"], None)

    # Use a singular resource discriminator so the input contract is shared by both record types.
    RecordType = Literal["lead", "customer"]

    @api.get("/records/{kind}/{record_id}/activity", response_model=schema.Page[schema.RecordEvent], tags=["Activity"])
    def history(kind: RecordType, record_id: UUID, auth: Auth, limit: Limit = 25, offset: Offset = 0):
        links = relation(kind, record(auth, kind, record_id))
        return crm.timeline(*auth, *links, limit, offset)

    @api.post("/records/{kind}/{record_id}/activity", status_code=204, tags=["Activity"])
    def note(kind: RecordType, record_id: UUID, form: models.ActivityInput, auth: Auth):
        account, lead_id = relation(kind, record(auth, kind, record_id))
        crm.activity(*auth, "Note added", form.note, account, lead_id)

    @api.get("/followups", response_model=schema.Page[schema.Followup], tags=["Follow-ups"])
    def list_followups(auth: Auth, state: State | None = None, limit: Limit = 25, offset: Offset = 0):
        return crm.followups(*auth, state, limit, offset)

    @api.get("/records/{kind}/{record_id}/followups", response_model=schema.Page[schema.Followup], tags=["Follow-ups"])
    def record_followups(kind: RecordType, record_id: UUID, auth: Auth,
                         limit: Limit = 25, offset: Offset = 0):
        links = relation(kind, record(auth, kind, record_id))
        return crm.followups(*auth, None, limit, offset, *links)

    @api.post("/records/{kind}/{record_id}/followups", response_model=schema.Followup, status_code=201, tags=["Follow-ups"])
    def schedule_followup(kind: RecordType, record_id: UUID, form: models.FollowupInput, auth: Auth):
        links = relation(kind, record(auth, kind, record_id))
        return crm.add_followup(*auth, form, *links)

    @api.get("/followups/{followup_id}", response_model=schema.Followup, tags=["Follow-ups"])
    def get_followup(followup_id: UUID, auth: Auth):
        return crm.get_followup(*auth, followup_id)

    @api.patch("/followups/{followup_id}", response_model=schema.Followup, tags=["Follow-ups"])
    def reschedule(followup_id: UUID, form: models.FollowupDueDate, auth: Auth):
        return crm.reschedule_followup(*auth, followup_id, form.due_at)

    @api.post("/followups/{followup_id}/complete", response_model=schema.Followup, tags=["Follow-ups"])
    def complete(followup_id: UUID, form: models.Completion, auth: Auth):
        return crm.complete_followup(*auth, followup_id, form.note)

    @api.post(
        "/leads/{lead_id}/convert", response_model=schema.Project, status_code=201, tags=["Projects"],
        responses={200: {"description": "Project already exists", "model": schema.Project}},
    )
    def convert(lead_id: UUID, form: models.ProjectInput, response: Response, auth: Auth):
        project, created = convert_project(*auth, lead_id, form)
        response.status_code = 201 if created else 200
        return project

    @api.get("/projects", response_model=schema.Page[schema.Project], tags=["Projects"])
    def list_projects(auth: Auth, limit: Limit = 25, offset: Offset = 0):
        return crm.projects(*auth, limit, offset)

    @api.get("/projects/{project_id}", response_model=schema.Project, tags=["Projects"])
    def get_project(project_id: UUID, auth: Auth):
        return crm.project(*auth, project_id)

    @api.put("/projects/{project_id}/manager", response_model=schema.Project, tags=["Projects"])
    def set_project_manager(project_id: UUID, form: models.ProjectAssignment, auth: Auth):
        return crm.assign_project(*auth, project_id, form.manager_id)

    if demo:
        @api.post("/auth/demo", response_model=schema.Profile, status_code=201, tags=["Identity"])
        def demo_workspace(request: Request, response: Response):
            from .demo import seed_workspace
            limiter.check(request, "demo", 8)
            with db.transaction(write=True) as tx:
                who = seed_workspace(tx)
                return open_session(response, tx, who, request.cookies.get(platform.COOKIE))

    @app.get("/", include_in_schema=False)
    def index():
        headers = {}
        if finance:
            headers["Content-Security-Policy"] = (
                "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                "font-src 'self'; connect-src 'self'; frame-src 'self'; base-uri 'none'; "
                "frame-ancestors 'none'; form-action 'self'"
            )
        return FileResponse(STATIC / "index.html", headers=headers)

    suite.mount(api, Auth, db, finance)
    app.include_router(api)
    if finance:
        finance.mount(app, db)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
