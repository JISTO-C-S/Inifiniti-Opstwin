# Strategy and orchestration in OpsTwin v1.9

Both modules use the existing workspace login, roles and Activity Log. The main Overview also shows counts for approved objectives, active and overdue initiatives, and orchestration runs awaiting approval, blocked or completed.

## Walkthrough for a management meeting

1. Open **Workspace → Business strategy** and create an objective with its rationale, owner and deadline. A manager can create a child objective under an approved parent.
2. Record a source and observation date under **Evidence**. Use SWOT or PESTLE categories for factors that shape the decision and **Competitor** for comparative findings. Mark the evidence **Verified**, **Preliminary** or **Assumption**. The label records the team's assessment. A source URL is optional.
3. Compare options under **Scenarios**. Enter assumptions, estimated investment and benefit, and staff days needed. The estimates are displayed alongside net benefit and estimated ROI.
4. An owner or admin records the objective decision and rationale. Approval requires recorded evidence. When the objective has scenario options, choose one on approval.
5. Define key results with a baseline, target and unit. After approval, the objective owner or an admin records an observation and its source. The **Review pack** flags overdue work and key results that move away from a target or miss it by the deadline. It also shows evidence quality counts and linked child objectives.
6. Propose an initiative with an owner and due date. Select **Start activation** and **Advance step**. Switch to an independent active owner or admin to review it, then return to the original requester and advance the approved run. The assigned owner receives a workspace notification.
7. Record the initiative outcome. To calculate actual ROI, record cost, benefit and the source together. With the selected scenario and financial results for every initiative under the objective, the review pack shows actual benefit minus forecast benefit.

The user's role determines access to the strategy portfolio. Owners, administrators, sales managers, project managers, department managers and finance users can view the portfolio and own objectives and initiatives. Only the recorded owner or an administrator can enter a key result observation or close an active initiative.

## Runtime workflows

| Request | Starts from | Execution |
|---|---|---|
| Collect KPI snapshot | Agent orchestration | Reads role-scoped local KPI sources and stores the values, source references and timestamps in the run |
| Remind management action assignee | An assigned action in Command Centre | Rechecks the assignment and requester, then records and verifies an in-app reminder with the existing one-hour duplicate rule |
| Activate strategic initiative | A proposed initiative | Verifies dependencies, requests an independent owner or admin decision, then assigns and verifies the initiative |

**Agent orchestration** lists the registered workflows and sample requests. Each run has a fixed, ordered plan and advances one step at a time from the browser or authenticated API. The original requester advances steps. Admins see runs in their workspace. Other authorised managers see their own runs. Approval, retry, pause, stop and result changes are recorded in the run trace and the workspace activity log where applicable.

A run has a deadline, up to six step attempts and up to two retries after an initial retryable failure. Browser advances carry the expected step count to reject stale or repeated submissions. The owner or admin can pause execution workspace-wide. An individual run can also be paused or stopped. The workspace switch applies before the next step. SQLite uses a workspace write transaction, and PostgreSQL adds tenant row policies and statement-level time limits for execution steps.

The runtime reports the percentage of closed runs that completed, retries per attempt, attempts per completed run, average elapsed time across up to 50 recent completions, and recorded policy denials. Step attempts are the execution budget. The included workflows make no paid model calls or external tool calls. The snapshot workflow uses local metrics and does not call the separate Finance service. Finance receivables can still be viewed in the Command Centre when Finance is available.

## Measurement definitions

| Measure | Calculation |
|---|---|
| Key result progress | (Actual − baseline) ÷ (target − baseline), shown as a percentage. A decreasing target is supported. |
| Initiative activation | Active or completed initiatives ÷ proposed, active and completed initiatives |
| ROI | (Benefit − cost) ÷ cost. Requires a positive cost and a recorded benefit. |
| Portfolio benefit variance | Sum of recorded initiative benefits − benefit in the approved scenario. Requires every initiative on the objective to have a financial closeout. |

Strategy evidence, actuals and estimates are entered by workspace users. The release has no market-data crawler, automatic competitor feeds, autonomous background agents, general workflow builder or model-spend allocator.

## Upgrade from v1.8

Stop the running server with **Ctrl+C**. Back up the project and its live data, then apply the v1.9 patch from the project root. The additive core database migration runs at startup. Reuse the existing live and Finance database settings.

```powershell
Set-Location 'D:\infiniti-opstwin'
git apply --check "$env:USERPROFILE\Downloads\OpsTwin_v1.9.patch"
git apply "$env:USERPROFILE\Downloads\OpsTwin_v1.9.patch"
python .\run.py --live --finance --port 8001
```

If the patch check reports conflicts, keep the existing project and reconcile against the full release in a separate folder. Open [OpsTwin](http://127.0.0.1:8001) and sign in as an authorised user. For a fresh installation, use the full ZIP and the README setup. The interactive API reference is served at `/docs` when the app runs.
