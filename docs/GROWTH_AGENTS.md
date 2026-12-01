# Growth agents in OpsTwin v1.10

Open **CRM & Delivery → Prospect workflows** for lead generation and outbound. Open **CRM & Delivery → Growth agents** for target accounts, inbound campaigns, deal strategy and channel partners. The existing CRM, Overview, notifications and Activity Log receive the corresponding activity.

## Coverage and operator workflow

| Agent | What to do in OpsTwin | Outside the workflow |
|---|---|---|
| 5. Lead Generation & Prospect Intelligence | Define an ICP with industry, territory, exclusions, campaign criteria and permitted provider names. Use those criteria to export candidates from an approved provider. Paste the export into **Import approved candidates** or enter a single prospect. Check recorded data against its dated source and record permission evidence. OpsTwin screens existing prospects, CRM accounts, exclusions and the shared suppression list. It computes fit and intent separately, explains the checks, and recommends a next step. Route an eligible record to a CRM owner with an optional follow-up. | Provider search, enrichment and business contact verification are performed by the operator or the approved provider. OpsTwin does not crawl sources, verify mailbox ownership or infer missing contacts. |
| 6. Account-Based Marketing & Relationship Mapping | Select a CRM account. Record dated business-unit research, stakeholder hypotheses and sourced verified business contacts. Map relationships and use cases, plan coordinated touches, choose relevant content, and open the review brief. Log meetings, buying signals and account changes. Signals create internal notifications. Revise the plan based on engagement. | The team records research and engagement evidence. OpsTwin does not monitor external accounts for changes. |
| 7. Inbound Marketing & Demand Generation | Define objectives and segments, log audience questions, draft content and landing-page assets, enter SEO and nurture copy, and set a publish date, channel and cadence. Brand and legal reviewers sign off on each revision. Publish a reviewed Web or Social asset via the optional connector or capture a publication receipt from the approved channel. Log metric samples by variant, review conversion and spending, route consented enquiries to CRM, and record unsubscribes. | The publish date is an earliest permitted date. A user initiates publication. Email campaigns require an external system that enforces consent, unsubscribe and frequency rules. OpsTwin records channel totals and does not auto-ingest replies, analytics, or external leads. |
| 8. Outbound Sales & Intelligent Outreach | From the same prospect run, record the exact sourced relevance hypothesis in the draft and create a call brief or choose a review sequence. Obtain independent approval for that revision. Send a single message via the optional gateway or record delivery from an approved channel. Schedule an internal response review, classify replies, and suppress opt-outs or complaints. Interested replies route to CRM follow-up and meeting workflows. | Replies and confirmed meetings are recorded by users. There is no unattended sending, mailbox sync or bulk campaign dispatch in this module. |
| 9. Sales Pipeline & Deal Strategy | Link an open assigned CRM opportunity. Record need, budget, authority, timing, fit, discovery notes, decision criteria and risks. Plan the solution, record a forecast separately from the proposed price, capture Finance approval, prepare a proposal and negotiation brief, and log actuals. On win, OpsTwin updates CRM and invokes normal project handoff. On loss, complete loss analysis. | Pricing approval attests to the recorded revision. It does not fetch price lists, make commitments or transmit proposals. |
| 10. Partnerships & Channel Development | Create shortlist records with partner model, territory, score and strategic rationale. Capture candidate evidence, proposition, commercial options, due diligence and agreement inputs. Obtain independent legal and Finance sign-offs, record enablement and activate. Attribute referrals once per CRM lead, log revenue from its source, and track incidents and partner reviews. | Partner discovery and research use user-supplied permitted sources. Sign-offs and agreement references are internal records. OpsTwin does not negotiate, sign contracts or pay commissions. |

For partner and campaign approvals, use distinct active reviewers other than the creator. Legal sign-off is entered by an owner or admin based on the authorised legal review. Finance sign-off can be entered by a finance user or authorised admin. Brand sign-off can be entered by a sales manager or admin. Verify internal reviewer authority before recording a sign-off. Revised plans invalidate prior approvals where another decision is required.

The strategy screens are operator-assisted workflows. They organise evidence, calculate metrics, build briefs from entered facts, enforce gates and route work. They do not invoke a model to invent company details, contact information, product claims, availability or commercial terms. Do not enter sensitive personal traits or information sourced outside company policy.

## Prospect import

A sales manager or admin creates a target profile and enters the approved provider names as a comma-separated list. Export using the profile's industry, region, campaign filters and exclusions. Paste up to 50 rows per request. This is the CSV header used in the UI.

```csv
company,recipient,source_url,source_date,industry,region,business_role,evidence,permission_reference,contact_allowed,contact_verified,intent_kind,intent_signal,acquisition_cost
```

Use ISO dates and HTTPS source URLs. Enter `true` or `false` for the verification and permission flags. Intent options are `None`, `Public buying signal` and `Confirmed enquiry`. An intent signal needs an evidence reference. Use the workspace currency for cost. Exclusions match the normalized company name, industry, region or exact email domain. The import reports rejected, duplicate and suppressed rows without creating runs for those rows. New profiles created from the UI use the enhanced verification controls. Older profiles retain their existing manual approval route when advanced data has not been entered. Connector delivery always requires the enhanced checks.

## Optional gateway

OpsTwin exposes operator-confirmed dispatch for verified individual outbound email and approved Web or Social publication. The connector is disabled until the deployment sets `OPSTWIN_GROWTH_CONNECTOR_URL`, `OPSTWIN_GROWTH_CONNECTOR_TOKEN` and `OPSTWIN_GROWTH_CONNECTOR_WORKSPACE_ID`. Set the last value to the single workspace authorised to use this gateway. Use an HTTPS endpoint operated or approved by your organisation. No particular gateway vendor is bundled.

The gateway receives a POST with a bearer token, an `Idempotency-Key` header and an envelope containing `action`, `operation_id`, `workspace_id` and `payload`. The action is `outreach` or `publish`. Outreach provides the recipient, approved text, permission reference and revision. Publication provides channel, title, content, SEO and revision. The gateway must authenticate the request, verify the permitted workspace and channel, enforce recipient rules, and return the same receipt for an identical retry. It must reject a different payload for an operation ID already used. Return `{"operation_id":"<request operation_id>","status":"Delivered","reference":"<provider reference>"}` only after confirmed delivery or publication. Reconcile an uncertain response in the gateway before retrying. OpsTwin rechecks current approval and suppression, limits connector sends to 25 per workspace in a rolling day, and blocks recent repeat delivery to a recipient.

## KPI definitions

- Prospect metrics use enhanced assessments. Duplicate rate uses import attempts. Cost per qualified prospect uses entered costs in matching currencies. Opportunity conversion is the share of linked CRM leads that reached Won.
- Target account metrics count recorded engagement and meetings. Buying-group coverage compares distinct business-unit and role pairs with a verified entry against the mapped pairs. Pipeline totals reflect visible CRM records.
- Campaign metrics aggregate source-labelled samples by variant. Enter non-overlapping samples. Conversion divides reported enquiries by qualified visits. Cost per routed lead divides reported spending by the routed lead count.
- Deal metrics report stage progression and win rate. Forecast error compares forecast value with independently recorded close value. Margin needs a recorded actual cost. Date variance compares the recorded close day with the forecast date.
- Partner reporting keeps visible open pipeline, CRM won value and separately recorded sourced revenue distinct. Activation age uses the workflow’s first Active event.

## Update from v1.9

Stop the server and back up the workspace database. Apply `OpsTwin_v1.10.patch` from the existing project folder, then restart the app. The additive migration runs at startup.

```powershell
Set-Location 'D:\infiniti-opstwin'
$opsTwinPatch = "$env:USERPROFILE\Downloads\OpsTwin_v1.10.patch"
git apply --check $opsTwinPatch
if ($LASTEXITCODE -eq 0) {
    git apply $opsTwinPatch
    if ($LASTEXITCODE -eq 0) {
        python .\run.py --live --finance --port 8001
    }
}
```

Use the full ZIP for a fresh installation. The previous generic Campaigns and Partners registers remain available for historical records. Use the Growth agents entries for the new reviewed workflows.
