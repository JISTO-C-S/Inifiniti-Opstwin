# Specialist agents in OpsTwin v1.11

Open **CRM & Delivery → Specialist agents**. The tabs follow workspace permissions. Approved documents, CRM customers and Finance records stay in their existing modules. The Overview shows specialist workflow counts. The Activity Log records mutations.

## Coverage and operating boundaries

| Agent | Workflow and controls in OpsTwin | Inputs supplied outside the workflow |
|---|---|---|
| 11. Tender, RFP & Proposal Intelligence | Register approved sources and assign source-review ownership. Checks show when a source needs attention. Import dated notice exports or check a configured JSON feed to discover opportunities and notify the owner. Extract candidate requirements from tender text. Assign clauses, assess eligibility and risk, approve the bid/no-bid review, draft clause responses linked to approved document versions, and price from the published catalogue. The readiness check requires complete mandatory responses, confirmed eligibility, price lines and four consistency checks. Distinct Finance and signatory reviewers approve the final revision. Download the submission ZIP with its evidence index and permitted annexures. The signatory records the submission receipt. | An operator or source supplies tender text. Scanned documents need external OCR. Feed checks are operator-triggered. The authorised signatory submits through the tender portal. |
| 12. Customer Success, Retention & Expansion | Link a CRM customer and record contract handoff, onboarding milestones, adoption, priority support issues and consented feedback. Review the calculation of the health score and receive in-app alerts when it crosses below 65. Schedule a CRM business-review follow-up and generate a QBR review pack with evidence. Record renewal dates and forecasts, draft the renewal proposal, track expansion, and record feedback and referrals. | Usage, support, satisfaction and renewal actuals are user-supplied. Product telemetry, help-desk and contract systems are not polled. |
| 13. Product, Pricing & Offer Management | Maintain unique catalogue codes, sourced facts, package options and release notes. Group feature and feedback evidence, review usage and margin, run deterministic price simulations and create priced offers. Sales and Finance reviewers authorise publication. Published prices stay active while a new draft is reviewed. Finance can approve an immutable discount exception against its published catalogue revision. Review release and lifecycle evidence in the pack. | Product and competitor evidence, cost inputs and actual usage/revenue are supplied by users. Publication is to the internal catalogue. |
| 14. Finance, Accounting & Cash Management | Use existing Finance invoices, vendor bills, approvals, tax codes and ledger. Load captured bill fields from Finance, compare supplier/tax evidence and reconcile PO, receipt and pre-tax amounts. Track independently resolved exceptions and GL coding evidence. Import statement lines. Match Finance transactions by reference, currency and amount. View live receivables and approved payables ageing. Prepare balanced journal drafts and post independently approved journals to the existing Finance ledger using an idempotent reference. Prepare reviewed payment runs, write-off drafts, tax reminders, cash scenarios and close packs. | Finance intake starts from an entered or imported Finance record. Bank CSV is provided by an operator. Filing and payment release happen in approved external systems. Payment-run, write-off and filing approvals here record review only. The close checklist closes the workflow record. The legacy ledger does not enforce a period lock from this checklist. |

### Tender feeds and submissions

1. A sales manager or workspace admin authorises each HTTPS source. Use **Log source check** for a portal review or **Import notices** for a permitted export.
2. For direct checks, set `OPSTWIN_TENDER_FEED_WORKSPACE_ID` to the authorised workspace UUID and put exact HTTPS feed URLs, one per line, in `OPSTWIN_TENDER_FEED_URLS`. Register the same URLs in the workspace. The **Check approved feed** action accepts a bounded JSON response and rejects redirects. Provide public or internally authorised read-only feeds. Use the importer for feeds that require their own source authentication.
3. Use the JSON format `{"notices":[{"title":"Deployment RFP","reference":"RFP-100","issued":"2026-12-01","deadline":"2026-12-15T17:00:00+05:30","text":"A1. The bidder must provide a certificate."}]}`. Duplicate references are skipped within the workspace. Fill in the bid rationale and signatory authority before beginning the eligibility review.
4. Work from the tender's exact clauses, sources and document versions. Share approved annexures with the signatory using Documents. No credentials, certification claims or commitments are inferred by OpsTwin.
5. A sales manager or admin records bid approval. A distinct Finance reviewer and authorised admin signatory approve the final package. The recorded signatory can log submission evidence after it has been sent.

### Finance controls and bank imports

Create an accounting period for the workspace currency. Use **Import bank CSV** with the header `reference,date,amount,direction` and ISO dates. Direction is `In` or `Out`; amounts are positive. Repeating identical lines is safe. A changed payload for an existing reference is rejected. Incoming lines match the payment reference on a Finance invoice payment. Outgoing lines match the bill number on a settled Finance vendor bill and its paid amount. Route all other cases through **Bank exception** and an independent reviewer.

Record bill validation with the Finance bill ID, optional received purchase ID, verified supplier and tax evidence, and GL coding rationale. This queues mismatches for review and leaves the source records intact. Record actual closing cash separately from forecast lines. Capture the applicable non-overlapping source data to avoid overstated counts or costs. Finance dates and amounts continue to come from the workspace's Finance service.

Journal drafts use chart-of-accounts IDs and decimal amounts. The preparer and approver must be different. Only the recorded active approver can post through **Cash & close**. The legacy direct journal endpoint routes journals of **100,000 or more in workspace currency** to this approval workflow. Lower-value manual journals still use the existing Finance entry screen. The cutoff applies per journal. Payment-run and tax approvals do not initiate transfers or filings.

### KPI definitions

- **Tender.** Mandatory compliance covers the latest requirement and its linked approved response. The bid fit score counts confirmed mandatory requirements. On-time rate uses recorded submission timestamps versus the tender deadline. Win rate uses decided submitted tenders. Bid costs sum recorded preparation costs.
- **Customer success.** Health averages available adoption-to-target, unresolved priority support and consented satisfaction components. The support component starts at 100 and falls by 25 per unresolved priority issue, down to zero. No evidence produces an unavailable score. Time-to-value starts at plan creation and ends at the first recorded value milestone. Renewal and churn rates use closed renewal outcomes.
- **Catalogue.** Adoption, feature usage and attach rates use explicitly recorded eligible denominators. Margin uses recorded revenue less the controlled cost snapshot for the units sold. Price realisation compares actual revenue with the published list-price baseline recorded with each sample.
- **Finance.** Match and exception rates are shares of captured bills. Cash forecast is opening cash plus planned inflows minus planned outflows. Forecast error uses the absolute difference relative to the absolute recorded closing cash. Close time runs from period end to recorded close. Live ageing separates current, 1–30, 31–60 and 61+ days in the default Finance currency.

## Upgrade from v1.10

Stop the server and back up the workspace data. Save the patch in Downloads. Apply the patch and rebuild the Finance API before restarting. The full ZIP already includes the updated Finance build for a fresh installation.

```powershell
Set-Location 'D:\infiniti-opstwin'
$opsTwinPatch = "$env:USERPROFILE\Downloads\OpsTwin_v1.11.patch"
git apply --check $opsTwinPatch
if ($LASTEXITCODE -eq 0) {
    git apply $opsTwinPatch
    if ($LASTEXITCODE -eq 0) {
        npm.cmd run build --workspace=apps/api --prefix finance
        if ($LASTEXITCODE -eq 0) {
            python .\run.py --live --finance --port 8001
        }
    }
}
```

If Finance dependencies are missing, run `npm.cmd ci --include=dev --prefix finance` and `npm.cmd run generate --prefix finance` before building. Use your existing database configuration. The additive Core database migration runs on startup.
