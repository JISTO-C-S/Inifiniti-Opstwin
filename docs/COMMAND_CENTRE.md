# AI Business Command Centre

Open **Workspace → Command Centre**. Owners, admins and department managers see KPIs according to their existing module access. Employees see their own assigned and completed management actions.

## Run a review

1. An owner or admin sets a target and materiality tolerance for a KPI. Headcount uses a minimum. The other company KPIs use maximums. Receivables targets are specific to the workspace currency.
2. Select **Collect snapshot** to save today's readings and update the exception queue. The scorecard reads fresh source data on each visit. A missing or stale Finance reading shows **Unavailable** and cannot close an existing exception. The latest saved observation per local day is retained for each reviewer and role.
3. Choose **Daily view** or **Weekly view** to compare current values with the earliest saved reading in the selected lookback. The same views show variance, exceptions, a decision brief and high or urgent actions assigned to the same person on the same day. Use **Print meeting pack** for a printable view of the current report.
4. Ask about tasks, CRM follow-ups, staffing, purchases, stock, budget approvals, IT tickets or receivables. Answers include the actual, target, variance, source link and observation time when applicable. Begin with `Draft an action to ...` to open a proposal prefilled with a title. Titles, owners and due dates are confirmed by the person submitting the proposal.
5. A separate owner or admin reviews the proposal. Approval assigns the action and notifies its assignee. Open an assigned action to record an outcome. Owners, admins and the proposer can send an in-app reminder.

## Measures

- **KPI coverage** is the share of visible KPIs with actual values. It does not count unavailable sources as zero.
- **Decision-to-assignment time** measures proposal creation to approval and assignment.
- **Exception resolution time** runs from the first confirmed out-of-tolerance snapshot to a confirmed in-tolerance snapshot.
- **Action closure** measures completion of actions assigned within the selected lookback.
- **Sales forecast backtest error** compares the mean of the prior three completed months with the latest completed month's actual. It needs orders in all four months and a non-zero actual. The calculation uses currently available historical orders.

The release uses deterministic question matching and the existing OpsTwin module data. Snapshot collection and reminders are user-triggered. Scheduled summaries, external ERP ingestion, and free-form model-based analysis are outside this release. The source examination steps remain with the reviewer.

## Upgrade from v1.7

Stop the app and apply the patch from the project root. Launch using the existing database settings. A migration adds Command Centre tables on startup.

```powershell
$patch = Join-Path $env:USERPROFILE 'Downloads\OpsTwin_v1.8.patch'
git apply --check $patch
git apply $patch
python .\run.py --live --finance --port 8001
```
