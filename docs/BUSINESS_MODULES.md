# OpsTwin business modules

The additional modules use the existing OpsTwin account, workspace and database. The Finance portal uses the PostgreSQL connection described in [FINANCE.md](FINANCE.md).

## Explore the modules

| Module | Typical workflow |
| --- | --- |
| Business assistant | Ask about overdue tasks, lead follow-ups, stock, recruitment, IT tickets, or sales forecasts. Type or dictate “Open projects” to navigate. Recommendations link to the relevant screen. |
| CRM and Sales | Use Leads for prospects and your sales pipeline. From a Won lead, open Sales orders and create a draft. Confirm or fulfil it from the register. Quotations open the Finance portal. |
| HR and People | Add a candidate, move them to Offered, then Hire to create their employee record. Link a workspace account to allow employee self-service. In Attendance, record check-in and check-out. Draft monthly payroll from base pay plus additions minus deductions, approve it, and record payment with a reference. |
| Project planning | Open a project plan from the CRM project or the sidebar. Set a deadline, create milestones, assign tasks with due dates, and allocate planned hours for team members. Assignees can update the status of their tasks. |
| Finance and Approvals | Use the existing invoice, quote, vendor bill, expense, payment, reporting, and approval screens with `--finance`. |
| Inventory | Create suppliers, stock items and warehouses. Draft a purchase for an item, submit it, approve it and receive it once. Receipts post to stock. The movement log also supports manual receipts, issues and warehouse transfers. |
| Workflows | Configure a notification, project task assignment, or approval reviewer for a supported trigger. Pause or edit rules and review their execution history. |
| Communication | Add a workspace chat channel, post messages and schedule a video meeting. Messages update every five seconds while the chat is open. |
| Analytics | Inspect accessible KPIs and recommendations, refreshed every 15 seconds. The monthly sales forecast averages confirmed order values from the three completed months in the workspace currency. |
| Documents | Upload a file up to 2 MiB, add new versions, share with specific members and request approval on a version. Reviewers record a decision and reason. |
| IT management | Register assets, assign them to employees, and track support tickets. Configure monitors that accept periodic status reports from a system you control. |

## Staff access and automation

In **Team & access**, invite someone with **HR Manager**, **Inventory Manager** or **IT Manager** to grant access to that department. Employees see their own linked HR and payroll records and their IT assets or support tickets. Document access follows the owner, shares, and version reviewers.

**Workflows** supports Project created and Sales order confirmed for task assignment. Document submitted and Purchase submitted support approval routing. IT ticket opened can trigger a notification. The workflow runs with the triggering action and records its outcome. Reviewers make the final decision. The **Notifications** page shows the updates addressed to the signed-in user.

Payroll records additions, deductions and the payment reference entered by HR. Payroll calculations use the amounts provided by the user, and approval and payment recording are internal ledger steps. Procurement currently records one stock item per purchase order and receives the order in full.

## Voice, Ollama and meetings

The assistant answers supported workspace questions directly from the current metrics. To use an Ollama model, start Ollama, pull a model and set its exact name before launching OpsTwin.

```powershell
$env:OPSTWIN_OLLAMA_MODEL = 'qwen2.5:7b-instruct'
.\.venv\Scripts\python.exe .\run.py --live
```

Ollama is optional. OpsTwin sends the question and role-scoped aggregate figures to the local model. The assistant uses built-in workspace answers if the model is unavailable. Voice dictation uses your browser's speech recognition. Browser support varies and some browsers use a speech service. See [MDN SpeechRecognition](https://developer.mozilla.org/en-US/docs/Web/API/SpeechRecognition).

Video scheduling accepts an existing HTTPS meeting link or generates a Jitsi room link. Clicking **Join meeting** opens the video provider. The host may need to sign in to start a public Jitsi room. See [Jitsi room authentication](https://jitsi.org/blog/authentication-on-meet-jit-si/).

## Send an IT heartbeat

In **IT management → Monitoring**, create a monitor and copy its endpoint and token. Configure the system to POST its status at the expected interval. The monitor shows Healthy, Degraded or Down from the latest report and changes to Stale after two missed intervals. Rotating the token invalidates the old token.

```powershell
$heartbeatEndpoint = Read-Host 'Monitor endpoint'
$tokenInput = Read-Host 'Monitor token' -AsSecureString
$heartbeatToken = [System.Net.NetworkCredential]::new('', $tokenInput).Password
Invoke-RestMethod -Uri $heartbeatEndpoint -Method Post -ContentType 'application/json' -Headers @{'X-OpsTwin-Heartbeat' = $heartbeatToken} -Body '{"status":"Healthy"}'
```

The endpoint responds with HTTP 204 when it accepts a heartbeat. The reporting system needs a network route to the OpsTwin host. A localhost URL is usable on the workstation running OpsTwin.

## API and tests

The additional authenticated routes are under `/api/v1/suite/`. The [OpenAPI contract](openapi.json) describes request fields and transitions. From the project directory, run `python -m unittest discover -s tests -p test_suite.py -v`. By default the tests use SQLite. Set `OPSTWIN_TEST_POSTGRES_URL` to a dedicated test database to exercise the same flows on PostgreSQL.

## Business registers

Open **Business registers** in the sidebar and use **Change register** to select a functional area. Records have search, status filters, deadlines, an individual history and role-scoped transitions. Employee leave, facility and department requests and field visits are private to their submitter and authorized reviewers. Reviewers can check the status history and send an in-app notification by changing a record status. The [catalogue matrix](MODULE_COVERAGE.md) describes the supported workflows and their limits.
