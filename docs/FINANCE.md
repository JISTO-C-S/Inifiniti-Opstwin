# Finance & Approvals

## Connect PostgreSQL

The CRM and Finance stores are independent. Your existing local Core database is `data/opstwin-live.db`. The finance service runs its included Prisma migrations against the PostgreSQL schema in `OPSTWIN_FINANCE_DATABASE_URL`.

### Local PostgreSQL

Create an empty database named `opstwin_finance` in PostgreSQL with a login role that owns it. Set the connection URI with your own role, password, host and port. Open PowerShell in the merged app folder.

```powershell
$financeDb = Read-Host 'Paste the Finance PostgreSQL connection URI' -AsSecureString
$env:OPSTWIN_FINANCE_DATABASE_URL = [System.Net.NetworkCredential]::new('', $financeDb).Password
```

A local URI has this shape.

```text
postgresql://ROLE:ENCODED_PASSWORD@localhost:5432/opstwin_finance?schema=public
```

### Supabase PostgreSQL

Use a dedicated schema such as `opstwin_finance` and a login role that owns it. See [Supabase Prisma setup](https://supabase.com/docs/guides/database/prisma) for the Session pooler URI. Use its port 5432, add `sslmode=require&schema=opstwin_finance` as URI parameters, and keep the schema private from the Supabase Data API. Migrations require the role to be able to create tables in that schema. Enter the URI using the same PowerShell commands above.

A prior standalone Finance installation uses its own user and workspace IDs. This release integrates its code, APIs, and migrations. Use a fresh finance database or schema for the merged app. Historical standalone finance records would need an explicit tenant and record migration.

## Use the modules

| Area | Workflow |
| --- | --- |
| Finance overview | See collections, overdue balances, approval requests and unread notifications |
| Quotes | Create an estimate linked to a CRM project and convert it to an invoice |
| Invoices | Add line items, record full or partial payments, use tax codes, check overdue invoices, and import or export CSV |
| Expenses and vendor bills | Create drafts, submit for approval and record reimbursements or vendor payments |
| Approvals | Configure approval steps, approve or reject with a reason, and review the decision history |
| Notifications | See assignments and approval decisions through the Finance bell |

An employee can submit an expense and a separate authorized person can approve it. The same account cannot approve its own request. Use an owner and a Finance User in separate browser sessions to test this. If the decision is denied, check the current approval step and the reviewer's role.

## Application entry points

The launcher starts FastAPI and one loopback NestJS service. The browser uses one origin. FastAPI reads the current Core session and scopes workspace identity before calling the Finance service. Finance stores copies of the workspace, membership roles, and project IDs needed for its records. Form selections and access rights are derived from the live Core workspace.

| Path | Purpose |
| --- | --- |
| `/` | Sign-in and Core CRM |
| `/operations/` | Finance & Approvals |
| `/api/operations/session` | Current Finance session profile |
| `/api/operations/project-options` | Search allowed CRM projects |
| `/api/operations/finance/*` | Finance records, tax codes and payments |
| `/api/operations/approvals/*` | Approval requests, rules and decisions |
| `/api/operations/dashboard/*` | Summary and reports |
| `/api/operations/notifications/*` | Notifications for the active user |

The included Render blueprint deploys the Core CRM service. The complete launcher was tested against PostgreSQL with both applications running locally.
