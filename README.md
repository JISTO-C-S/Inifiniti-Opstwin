# Infiniti OpsTwin v1.11

CRM, Sales, Project Planning, HR, Inventory, Finance, Workflow, Communication, Analytics, Documents, IT and the Business Assistant share one OpsTwin workspace. Sign in once with the existing OpsTwin account. Finance uses the same company and roles. Quotes, invoices, expenses and vendor bills can link to a CRM project. Selecting a project on a quote or invoice can fill its client details.

## Specialist agents

Open **CRM & Delivery → Specialist agents** to manage tender submissions, customer success, product pricing and governed cash workflows. See the [specialist workflow and upgrade guide](docs/SPECIALIST_AGENTS.md).

## Growth agents

Use **CRM & Delivery → Prospect workflows** for verified lead intake and approved outbound. Open **Growth agents** for account mapping, inbound campaigns, deal strategy and channel partnerships. See the [coverage, workflow and upgrade guide](docs/GROWTH_AGENTS.md).

## Business strategy and agent orchestration

Open **Workspace → Business strategy** to record evidence, compare scenarios, define OKRs and review initiative outcomes. Use **Workspace → Agent orchestration** to follow approved initiative activation, KPI snapshots and management-action reminders. Both contribute to the existing Overview and Activity Log. See the [workflow and upgrade guide](docs/STRATEGY_AND_RUNTIME.md).

## AI Business Command Centre

Open **Workspace → Command Centre** for source-backed KPIs, exceptions, daily and weekly management packs, and approved action tracking. Staff can open the same menu to complete their assigned actions. See [Command Centre](docs/COMMAND_CENTRE.md) for setup, measure definitions and upgrade instructions.

## Prospect workflows

Open **CRM & Delivery → Prospect workflows**. Start by creating a target profile, then collect permitted source evidence for a prospect. OpsTwin qualifies the prospect, prepares a reviewable draft and creates a linked CRM lead when approval is requested. Assign a second eligible workspace member to review outreach. The module records delivery, replies, opt-outs and confirmed meetings with a versioned execution history. See [Engineering handover coverage and workflow guide](docs/PROSPECT_WORKFLOWS.md).

If upgrading v1.6.1, stop the app, back up its local data, then apply `OpsTwin_v1.7.patch` from the project root and restart with your usual command. The release applies additive migrations to the core database during startup. For a fresh setup, unpack the full ZIP and follow the local startup instructions below.

## Quick demo

From the extracted `infiniti-opstwin` folder, run the commands below. The demo seeds a separate sample workspace with project tasks, inventory, payroll, chat and an order history.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\requirements.txt
.\.venv\Scripts\python.exe .\run.py --demo
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) and select **Open demo workspace**. Use `--live` for your local workspace. Finance starts automatically when its database URI is configured. Use `--live --finance` to require Finance or `--no-finance` to run Core alone. See [Business modules](docs/BUSINESS_MODULES.md) for workflows and available roles.

## Run the complete app on Windows

Use Python 3.11 or newer, Node.js 22 or 24 with npm, and a dedicated PostgreSQL database or schema for Finance. Open PowerShell in the project folder containing both `run.py` and `finance`.

1. Set up Python in this checkout. If you already have a working active environment, reuse it and run the install command with `python -m pip`. If you inherited a virtual environment from another checkout or a previous archive, create one under a new folder name.

   ```powershell
   python -m venv .venv-v15
   .\.venv-v15\Scripts\python.exe -m pip install -r .\requirements.txt
   ```

2. Install and build Finance from the project root. The download already includes the API and browser build outputs. A fresh Git clone needs the build step.

   ```powershell
   npm ci --include=dev --prefix finance
   npm run setup --prefix finance
   ```

3. Set up your PostgreSQL connection using [the Finance database guide](docs/FINANCE.md). Enter the URI privately in this PowerShell session.

   ```powershell
   $financeDb = Read-Host 'Paste the Finance PostgreSQL connection URI' -AsSecureString
   $env:OPSTWIN_FINANCE_DATABASE_URL = [System.Net.NetworkCredential]::new('', $financeDb).Password
   ```

4. To upgrade an existing installation, stop the old server. Back up its Core and Finance data. If Core uses SQLite, copy its existing `data\opstwin-live.db` into the new project's `data` folder. If Core uses PostgreSQL, set `OPSTWIN_DATABASE_URL` and install `requirements-postgres.txt` before starting. Point Finance to its existing OpsTwin Finance schema when upgrading.

5. Start the combined service.

   ```powershell
   .\.venv-v15\Scripts\python.exe .\run.py --live --finance
   ```

6. Open [http://127.0.0.1:8000](http://127.0.0.1:8000) and sign in as **admin@infiniticodetech.com**. A fresh database prompts for a new owner password. Open **Overview** to see CRM, projects, business operations and Finance together. The **Finance** group in the main sidebar opens the sections available to your role.

Use **Ctrl+C** in the launcher terminal to stop the app. Use `--demo --no-finance` to try the sample workspace with SQLite, or `--demo --finance` with a disposable Finance schema. To select a different browser port, pass `--port 8001`.

If the Finance screen says it is disabled, check that your URI is exported in the terminal launching OpsTwin. If Finance startup fails before a browser opens, follow the terminal's first error for the missing dependencies, build output, PostgreSQL connection, migration or loopback port. [Finance database and setup](docs/FINANCE.md)

If you are applying the v1.5 patch to the original GitHub checkout, run this from the repository root. The second command removes the previously committed virtual environment from Git's index while keeping your local files.

```powershell
git apply --check "$env:USERPROFILE\Downloads\OpsTwin_v1.5.patch"
git apply "$env:USERPROFILE\Downloads\OpsTwin_v1.5.patch"
git rm -r --cached --ignore-unmatch .venv-opstwin
```

### Upgrade Activity Log from v1.6

Stop the local server, apply `OpsTwin_v1.6.1.patch` in the project root, rebuild Finance with `npm.cmd run setup --prefix finance` and restart with your existing database settings. The Activity Log now reads existing Finance audit events and newly recorded workspace changes. The first page refreshes every 15 seconds while open.

### Upgrade an existing v1.5 checkout

Stop OpsTwin. From the project root, apply the v1.6 patch and rebuild Finance.

```powershell
git apply --check "$env:USERPROFILE\Downloads\OpsTwin_v1.6.patch"
git apply "$env:USERPROFILE\Downloads\OpsTwin_v1.6.patch"
npm.cmd run setup --prefix finance
python .\run.py --live --finance
```

You can also extract the v1.6 ZIP to a fresh folder and copy your existing live SQLite database into its `data` folder while the server is stopped. Use the same Finance PostgreSQL connection URI to keep your Finance records. The Finance build comes with the ZIP. Run `npm.cmd ci --include=dev --prefix finance` and `npm.cmd run generate --prefix finance` to prepare its dependencies and Prisma Client.

For an existing SQLite owner password reset, stop OpsTwin and run `.\.venv-v15\Scripts\python.exe .\tools\reset_opstwin_admin.py`.

## Try the main workflow

1. Open **Team & access** and select **Invite employee**. Choose Sales User, create the invitation, and copy the link. Open it in a private browser window to join as a second user on the same server.
2. Add a customer in **Customers**. Add a lead in **Leads**, link the customer, and assign it to the sales employee.
3. Open the lead to schedule a follow-up. Complete it with an outcome or add a separate activity note. The workspace overview and follow-up queue show due and overdue reminders.
4. Edit the lead and set its status to **Won**. Select **Create project**. The project keeps the original lead and customer IDs and the contact details recorded at handoff. Assign a project manager during or after conversion.
5. Use the workspace selector to create a second company. Its dashboard, CRM and projects reflect its own records. Switch back to the original company to continue.

## Roles

| Role | Workspace access |
| --- | --- |
| Company Owner | Company settings, team and administrative roles, workspace audit, all CRM and project records |
| Company Admin | Team and invitations for non-admin roles, workspace audit, all CRM and project records |
| Sales Manager | All CRM records, lead assignments, project handoffs and project-manager assignments |
| Sales User | Assigned leads, customers they own or access through an assigned lead, and linked project handoffs |
| Project Manager | Projects assigned to them and those projects’ customer handoff details |
| Finance User | Finance operations for the company, including invoices, bills, expenses and approvals |
| Department Manager | Company expense review, vendor bills, approval decisions and finance reports under the finance service's role rules |
| HR Manager | Recruitment, employee records, attendance and payroll |
| Inventory Manager | Suppliers, stock ledger, warehouses and procurement |
| IT Manager | Assets, support tickets, status monitors and their credentials |
| Employee | Their own linked HR records, work assignments, support tickets, expenses and approval requests |

Invitations are single-use links valid for seven days. Owners and permitted admins copy and share the link with the intended recipient. In-app follow-up reminders appear on the dashboard and in the follow-up queue. This release uses those workflows for invitations and reminders.

## Core PostgreSQL

SQLite is the default for local setup. To use PostgreSQL, install `requirements-postgres.txt` and set `OPSTWIN_DATABASE_URL` to the database URI before starting the server. Use a dedicated database or schema the app role owns. The app role must be able to create and migrate tables and must lack superuser and `BYPASSRLS` privileges. PostgreSQL row-level policies reinforce tenant isolation on customers, leads, projects, follow-ups and activity. Workspace membership and sessions are resolved in the application before each request.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-postgres.txt
$env:OPSTWIN_DATABASE_URL = 'postgresql://APP_ROLE:APP_PASSWORD@HOST:5432/DATABASE?sslmode=require'
.\.venv\Scripts\python.exe run.py
```

| Setting | Purpose |
| --- | --- |
| `OPSTWIN_DATABASE_URL` | SQLite file path or PostgreSQL connection URI |
| `OPSTWIN_ORIGIN` | Exact app origin for same-origin mutation checks behind a proxy |
| `OPSTWIN_SECURE_COOKIE=1` | Secure session cookie for HTTPS |
| `OPSTWIN_DEMO=1` | Enable creation of isolated sample workspaces |

For hosting Core and CRM with the included Render configuration, start with `python -m opstwin.hosted` using the settings in [DEPLOY.md](docs/DEPLOY.md). This launcher requires PostgreSQL, configures secure session cookies, and validates mutations against the configured HTTPS origin.

## Tests and documentation

The Core suite covers SQLite and PostgreSQL, including role-scoped access, hosted startup, invitations, and the CRM-to-project workflow. The Finance suite covers invoice math, approval rules, and the integrated portal with live PostgreSQL. See the commands below.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Use `OPSTWIN_TEST_POSTGRES_URL` with a dedicated non-superuser PostgreSQL test database to run the suite against PostgreSQL. The test role must be allowed to create and drop temporary schemas. The PostgreSQL row-policy test is skipped in the default SQLite run.

The optional Chromium smoke test uses Node.js 20+ and Playwright. Run these commands from the project folder. Set `OPSTWIN_TEST_PYTHON` to the virtual environment interpreter if Python dependencies are installed there.

```powershell
npm install --no-save playwright
npx playwright install chromium
$env:OPSTWIN_TEST_PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path
node tests/browser.cjs
```

- [Business module guide](docs/BUSINESS_MODULES.md)
- [Coverage of the 30 catalogue modules](docs/MODULE_COVERAGE.md)
- [API reference and examples](docs/API.md)
- [OpenAPI 3.1 contract](docs/openapi.json), also available from the running app at `/openapi.json`
- [Blueprint requirements and data model](docs/REQUIREMENTS.md)

## Finance build and tests

From the `finance` folder, run `npm ci --include=dev` and `npm run setup` to generate Prisma and build the API and static frontend. Run `npm test --workspace=apps/api -- --runInBand` for Finance unit tests.

To run the combined integration test, set `OPSTWIN_TEST_FINANCE_DATABASE_URL` to a dedicated disposable PostgreSQL schema and run `python -m unittest discover -s tests -p test_finance.py -v` from the project root. The test creates workspace and finance records in that schema.
