# Core Platform and CRM API

All endpoints use the `/api/v1` prefix. The app issues an HTTP-only `opstwin_session` cookie after registration, login, invitation acceptance or workspace switching. Cookies expire after 12 hours and are rotated when the active workspace changes.

Send `X-OpsTwin-Request: 1` on every state-changing request. Browser requests must have the same origin as the app. Send `X-Workspace-ID` with the active workspace UUID on workspace-scoped writes. It is optional on reads and verified if supplied. The backend derives the workspace and role from the session and membership. The header protects against a stale browser tab writing to a workspace after another tab switches.

## Endpoints

| Method and path | Purpose |
| --- | --- |
| `GET /health` | Check the application database connection |
| `GET /config` | Check whether demo mode and self-registration are enabled |
| `POST /auth/register` | Register a company and owner account when self-registration is enabled. Returns profile and starts a session |
| `POST /auth/login` | Start a session using email and password |
| `POST /auth/logout` | End the current session |
| `GET /me` | Return current user, role, permissions, active workspace and authorized workspaces |
| `POST /workspaces` | Create another company as the signed-in user and switch to it |
| `POST /workspaces/switch` | Switch to an active membership using `organization_id` |
| `PUT /workspace` | Set name, time zone and base currency as the owner |
| `GET /team` | List workspace members and invitations, including role choices |
| `GET /team/assignees` | Search active people available for `purpose=sales` or `purpose=project` |
| `PUT /team/{user_id}` | Set membership `role` and `active` state |
| `POST /invitations` | Create an expiring invitation and return the one-time `join_path` |
| `POST /invitations/accept` | Accept using the invite `token` and a password. New users also supply `name` |
| `DELETE /invitations/{invite_id}` | Revoke a pending invitation |
| `GET /audit` | List workspace activity events for the owner or admin |
| `GET /dashboard` | Retrieve permitted metrics, stage totals, reminders, recent records and `lead_attention` counts |
| `GET /customers` | Search by `q` and filter by `status` |
| `POST /customers` | Add a customer record |
| `GET /customers/{customer_id}` | Read a customer |
| `PUT /customers/{customer_id}` | Replace the editable customer fields |
| `DELETE /customers/{customer_id}` | Archive the customer and its leads. Handoff records are retained |
| `GET /leads` | Search by `q` and filter by `stage`, `assignee` or `attention`. Open includes New and Contacted |
| `POST /leads` | Add a lead linked to an existing customer or an inline new customer |
| `GET /leads/{lead_id}` | Read a lead and its associated project ID |
| `PUT /leads/{lead_id}` | Replace editable lead fields. Omission of `assigned_to` preserves the assignment |
| `DELETE /leads/{lead_id}` | Archive a lead |
| `GET /records/{kind}/{record_id}/activity` | List the scoped timeline for `kind=lead` or `kind=customer` |
| `POST /records/{kind}/{record_id}/activity` | Add a `note` |
| `GET /followups` | List reminders by `state` (Open, Overdue or Completed) |
| `GET /followups/{followup_id}` | Read a permitted reminder |
| `PATCH /followups/{followup_id}` | Change a pending reminder's `due_at` using an ISO 8601 timestamp with an offset. Returns 409 if completed |
| `GET /records/{kind}/{record_id}/followups` | List reminders related to a record |
| `POST /records/{kind}/{record_id}/followups` | Schedule a task, call, email or meeting reminder |
| `POST /followups/{followup_id}/complete` | Complete a reminder with an optional `note`. Repeated completion returns the original result |
| `POST /leads/{lead_id}/convert` | Create a project from a won lead |
| `GET /projects` | List permitted project handoffs |
| `GET /projects/{project_id}` | Read the project, linked IDs and customer contact snapshot |
| `PUT /projects/{project_id}/manager` | Assign an eligible project manager or clear the assignment using `manager_id: null` |

List responses have `items`, `total`, `limit` and `offset`. The team endpoint returns `members` and `invitations` with their counts. Defaults are 25 results per page, with a maximum of 100. Use ISO 8601 timestamps with offsets in request bodies. Enter lead amounts as decimal strings and read amounts as integer minor units plus a currency code. A lead retains the currency captured at creation. The dashboard totals open pipeline value in the currently configured workspace currency.

`attention` accepts `overdue`, `missing_followup`, `unassigned`, and `ready_for_handoff`. The first three apply to open leads. Overdue leads have at least one overdue pending lead reminder and sort by the oldest due date. Missing-follow-up leads have no pending lead reminder. Ready-for-handoff leads are Won and have no project yet. Categories can overlap, and both the counts and filtered lists follow the same lead access rules.

| Status | Meaning |
| --- | --- |
| 200 / 201 / 204 | Success, creation or success with no body |
| 401 | Missing or expired session, or incorrect credentials |
| 403 | Role permission or request-origin check denied |
| 404 | Record not visible in the current workspace or unusable invitation |
| 409 | Business rule conflict, stale workspace or conflicting write |
| 413 / 422 / 429 | Request too large, input validation error or too many auth attempts |

Validation errors return a human-readable `detail` and an `errors` array with the invalid `field` and its `message`.

## Example bodies

Register with `POST /auth/register`.

```json
{
  "organization": "Example IT Services",
  "name": "Asha Raj",
  "email": "asha@example.test",
  "password": "Replace with your own password",
  "timezone": "Asia/Kolkata",
  "currency": "INR"
}
```

Create with `POST /leads`, substituting an actual customer ID or using an inline customer.

```json
{
  "title": "Support portal",
  "customer": {
    "name": "Sample Company",
    "contact": "Riya George",
    "email": "riya@example.test"
  },
  "stage": "New",
  "source": "Referral",
  "amount": "125000.50"
}
```

Send a reminder to `POST /records/lead/{record_id}/followups`.

```json
{
  "title": "Confirm the delivery brief",
  "kind": "Call",
  "due_at": "2026-12-04T14:30:00+05:30"
}
```

Once the lead is Won, `POST /leads/{lead_id}/convert` accepts an optional `name`, `description` and `manager_id`. It records the project, lead and customer relationship and the contact snapshot in one transaction. It returns HTTP 201 for the first successful conversion and HTTP 200 with the same project on a retry. Use the returned project ID and customer ID in the delivery module. The project ID and tenant-constrained customer and lead relationships are persistent.

## Business modules

HR, project planning, inventory, sales orders, workflows, communication, analytics, documents, IT and the workspace assistant are under `/api/v1/suite/`. See [Business modules](BUSINESS_MODULES.md) for flows and [OpenAPI](openapi.json) for request and response shapes. An IT monitor uses its own heartbeat token to report health.


## Agent Orchestration and Business Strategy

- `GET /suite/runtime` returns the registered workflows, scoped run list and runtime metrics. `POST /suite/runtime/runs` accepts an idempotent request ID and a request matching a registered intent. Run endpoints under `/suite/runtime/runs/{id}` support inspection, advance, independent review, pause and stop. Advance requires the current `expected_steps` value. An owner or admin can set the workspace switch with `PUT /suite/runtime/policy`.
- `/suite/strategy/objectives` lists and creates objectives. Individual objectives support evidence, scenarios, key results, a management decision and initiative proposals. Observations are recorded at `/suite/strategy/results/{id}/observation` and outcomes at `/suite/strategy/initiatives/{id}/outcome`. Initiative activation is handled by the runtime.
- Use the [strategy and runtime guide](STRATEGY_AND_RUNTIME.md) for role rules, metrics and a walkthrough. Payloads are available in [OpenAPI](openapi.json).


## Revenue growth workflows

Use `/suite/prospects/imports` and `/suite/prospects/metrics` for approved-provider intake and qualification KPIs. The prospect run exposes routing, connector dispatch and internal follow-up. Account, campaign, deal and partner records live at `/suite/growth/{kind}`. Individual records provide a brief, revisioned review events and stage transitions. See [Growth agents](GROWTH_AGENTS.md) for the approval rules and connector contract.


## Specialist workflows

The module routes are under `/suite/specialist`. Use `/{kind}` to list and create records and `/{kind}/{id}` for revisioned evidence and stage transitions. The `/pack` resource assembles review evidence. Tenders also offer a permission-checked `/bundle` ZIP. Source checks, imports and authorised feed requests live under `/tender-sources`. Finance exposes ageing, bank CSV import, independent event approval and ledger posting. See [Specialist agents](SPECIALIST_AGENTS.md) for the workflow and examples.
