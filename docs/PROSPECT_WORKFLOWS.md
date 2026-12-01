# Prospect-to-meeting workflow

This implements the guided workflow from sections 8.1, 17, 18 and 22 of the Deep Execution Blueprint. It uses the existing OpsTwin workspace, CRM, meeting register, permissions and Activity Log.

## Operate a run

1. A workspace owner, admin or sales manager opens **Prospect workflows** and creates a target profile with industry, region and a revenue target.
2. A sales operator starts a run and records the company and email address. They supply an HTTPS source, the date they checked it, the facts it supports and the contact permission decision. Review sources before recording permission. OpsTwin stores the evidence and does not fetch or scrape the URL.
3. OpsTwin scores industry match (40), region match (30) and source age (30). Passing requires 100 points, evidence no more than 90 days old, contact permission and a recipient outside the workspace opt-out list. Qualification generates a draft from a fixed template that uses the company name without guessing an individual's identity.
4. The operator requests approval. OpsTwin checks for a matching company or email, creates a customer and linked lead atomically, and notifies eligible reviewers. An active owner, admin or sales manager other than the operator opens **Approval queue** and approves or returns the exact revision with a reason. Approval lasts 48 hours. A changed draft or changed evidence requires another decision.
5. The operator uses the approved recipient and message in their organization's approved communication channel and records the sent-message reference. OpsTwin validates approval and permission again and changes a New lead to Contacted. The system records the operator's report of delivery. An email connector would be required for independently verified delivery.
6. The operator classifies the reply and records its evidence reference. An interested reply adds a meeting follow-up to CRM. An opt-out adds the address to workspace suppression and closes the generated follow-up. A declined reply closes the workflow. The workflow performs no automatic external messaging.
7. After confirming the time and meeting link with the recipient, the operator enters them in **Record confirmed meeting**. OpsTwin saves the meeting in Communication and completes the follow-up. Calendar availability and invitations are handled by the operator.

The run detail shows its version, current state, score breakdown and evidence. **Execution history** records actor, timestamp, reason and the reviewed revision. Approval records bind the draft, recipient and supporting evidence. Operators see their own runs. Authorized reviewers can see runs in their workspace. Runs can be paused, resumed or cancelled with a reason. Earlier CRM work remains available after cancellation. The unified Overview shows open approvals and recorded meetings.

## Upgrade from v1.6.1

Run from the project root with the server stopped.

```powershell
$patch = Join-Path $env:USERPROFILE 'Downloads\OpsTwin_v1.7.patch'
git apply --check $patch
git apply $patch
python .\run.py --live --finance --port 8001
```

The Finance connection and installed Finance dependencies can be reused for an existing working v1.6.1 setup. The ZIP includes the compiled Finance UI and API for a fresh installation. Use the README for first-time dependencies and configuration.

## Handover scope

| Blueprint area | v1.7 coverage |
| --- | --- |
| Durable execution, permission gate, evidence and recovery | One versioned prospect workflow, persisted states, typed actions, independent approval, audit, expiry, pause, resume and cancel |
| Business development MVP | Target profile, manually researched leads, duplicate checks, deterministic qualification and drafting, CRM handoff, manual delivery/reply/meeting capture |
| Existing business modules | Keep using the current CRM, sales, projects, HR, procurement, finance, workflow, analytics and other workspace functions |
| Remaining blueprint work | Approved research sources and connectors, mail delivery and calendar integrations, generalized agent runner and workflow designer, evaluation infrastructure, agent invoice intake and the other specialist workflows |

The recommended first workflow can be exercised using two accounts in the same workspace. Automated tests cover tenant isolation, duplicate requests, invalid source input, approval invalidation and expiry, opt-outs, CRM follow-up creation and meeting recording.
