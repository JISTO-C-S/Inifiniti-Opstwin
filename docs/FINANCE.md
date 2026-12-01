# Finance & Approvals

## Connect PostgreSQL

The CRM and Finance stores are independent. Your existing local Core database is `data/opstwin-live.db`. The finance service runs its included Prisma migrations against the PostgreSQL schema in `OPSTWIN_FINANCE_DATABASE_URL`. A fresh Git checkout needs `npm ci --include=dev --prefix finance` and `npm run setup --prefix finance` from the project root.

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
| Quotes and Sales orders | Convert a project-linked quotation to an invoice. In **Invoices**, choose **Invoice a sales order** to prepare a draft from a confirmed order. |
| Invoices | Add line items, record full or partial payments, use tax codes, check overdue invoices, and import or export CSV |
| Expenses and vendor bills | Create drafts, submit for approval and record reimbursements or vendor payments |
| Approvals | Configure approval steps, approve or reject with a reason, and review the decision history |
| General Ledger | Create accounts, post balanced journals, and view a trial balance by currency and posting date |
| Notifications | See assignments and approval decisions in Finance notifications |

An employee can submit an expense and a separate authorized person can approve it. The same account cannot approve its own request. Use an owner and a Finance User in separate browser sessions to test this. If the decision is denied, check the current approval step and the reviewer's role.

## Application entry points

The launcher starts FastAPI and one loopback NestJS service. The browser uses one origin. FastAPI reads the current Core session and scopes workspace identity before calling the Finance service. Finance stores copies of the workspace, membership roles, and project IDs needed for its records. Form selections and access rights are derived from the live Core workspace.

| Path | Purpose |
| --- | --- |
| `/` | Sign-in and Core CRM |
| `/#overview` | Unified workspace and Finance overview |
| `/#finance-invoices` | Invoices inside the main workspace |
| `/operations/?tab=quotes` | Redirects to the equivalent workspace view |
| `/api/operations/session` | Current Finance session profile |
| `/api/operations/project-options` | Search allowed CRM projects |
| `/api/operations/sales-orders` | Search billable sales orders and prepare drafts at `/{order_id}/invoice` |
| `/api/operations/finance/*` | Finance records, tax codes and payments |
| `/api/operations/approvals/*` | Approval requests, rules and decisions |
| `/api/operations/dashboard/*` | Summary and reports |
| `/api/operations/notifications/*` | Notifications for the active user |

The included Render blueprint deploys the Core CRM service. The complete launcher was tested against PostgreSQL with both applications running locally.

## Sales order to invoice

In Core, mark a lead Won and create and confirm its sales order. When the deal has a project, the invoice copies its project link. In Finance, an Owner, Admin or Finance User can choose **Invoices → Invoice a sales order**, select a confirmed or fulfilled order with a positive amount, and enter a due date. OpsTwin creates one draft per workspace and source order. Retrying the same conversion returns that invoice. The draft uses the deal's currency and a line with the order amount. Review taxes and terms before moving it to Sent. Dashboard total amounts show workspace-currency amounts. Individual invoice rows show the invoice's currency.

## General Ledger

Choose **General ledger** in the sidebar's **Finance** group as a Company Owner, Company Admin or Finance User. Create an Asset account called Bank with code `1000` and a Revenue account called Services with code `4000`. Post a test journal with two lines. Debit Bank `100.50` and credit Services `100.50`. The report shows both account balances and the posting. The same reference cannot be posted twice in a workspace. Journal posting records an audit event.

Journals use the active workspace's default currency at the time of posting. The currency filter keeps balances in different currencies separate. To correct a posting, create a new reversing journal with a unique reference. The ledger presently uses manual journals. Invoice and bill events are recorded in their operational modules. Period close, bank reconciliation, statutory reports and automated posting remain catalogue requirements.

## Hosted use

The hosted launcher can start Finance when `OPSTWIN_FINANCE_DATABASE_URL` is configured and the host has both Python and Node.js plus the built Finance files. The included Render blueprint still provisions Core. Use the local combined run to validate a new Finance schema before changing a hosted deployment.
