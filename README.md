# Infiniti OpsTwin v1.4

CRM, Sales, Project Planning, HR, Inventory, Finance, Workflow, Communication, Analytics, Documents, IT and the Business Assistant share one OpsTwin workspace. Sign in once with the existing OpsTwin account. Finance uses the same company and roles. Quotes, invoices, expenses and vendor bills can link to a CRM project. Selecting a project on a quote or invoice can fill its client details.

## Quick demo

From the extracted `infiniti-opstwin` folder, run the commands below. The demo seeds a separate sample workspace with project tasks, inventory, payroll, chat and an order history.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\requirements.txt
.\.venv\Scripts\python.exe .\run.py --demo
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) and select **Open demo workspace**. Use `--live` for your local workspace and `--live --finance` to start it with the PostgreSQL-backed Finance portal. See [Business modules](docs/BUSINESS_MODULES.md) for workflows and available roles.

## Run the complete app on Windows

Use Python 3.11 or newer, Node.js 22 or 24 with npm, and a PostgreSQL connection for Finance. The ZIP contains the built Finance UI and API. Node packages and the platform-specific Prisma client install on your machine.

1. Extract the ZIP into a new folder and open PowerShell in its **infiniti-opstwin** folder, where you see `run.py` and `finance`.

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r .\requirements.txt
   Push-Location .\finance
   npm ci
   npm run generate
   Pop-Location
   ```

2. Set up a Finance database using [the database guide](docs/FINANCE.md). Set `OPSTWIN_FINANCE_DATABASE_URL` in your current PowerShell session.
3. If you already use OpsTwin v1.2 or v1.3, stop the old server and copy its `data\opstwin-live.db` into the extracted project's `data` folder before launching the new release for the first time. Your Core data and admin password carry over. Keep the previous database as a backup. If you configured `OPSTWIN_DATABASE_URL`, point it to the existing Core database or a backup copy as appropriate.
4. Start the combined service.

   ```powershell
   .\.venv\Scripts\python.exe .\run.py --live --finance
   ```

5. Open [http://127.0.0.1:8000](http://127.0.0.1:8000). Sign in as **admin@infiniticodetech.com**. A fresh database prompts you to set the owner password in PowerShell. In the sidebar, open **Finance & Approvals**. Use **Team & access** to invite a Finance User or Department Manager.

Use **Ctrl+C** in the launcher terminal to stop the app. `--live` alone runs Core and CRM. With a dedicated test database, `--demo --finance` opens the sample company and its CRM project for testing. `--port 8001` selects another local browser port.

For an existing SQLite owner password reset, stop OpsTwin and run `.\.venv\Scripts\python.exe .\tools\reset_opstwin_admin.py` from the project folder.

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
- [API reference and examples](docs/API.md)
- [OpenAPI 3.1 contract](docs/openapi.json), also available from the running app at `/openapi.json`
- [Blueprint requirements and data model](docs/REQUIREMENTS.md)

## Finance build and tests

From the `finance` folder, run `npm ci`, `npm run generate`, and `npm run build` to rebuild the included API and static frontend. Run `npm test --workspace=apps/api -- --runInBand` for Finance unit tests.

To run the combined integration test, set `OPSTWIN_TEST_FINANCE_DATABASE_URL` to a dedicated disposable PostgreSQL schema and run `python -m unittest discover -s tests -p test_finance.py -v` from the project root. The test creates workspace and finance records in that schema.
