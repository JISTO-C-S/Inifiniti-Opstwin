import { choiceRows, currencyField, f, notes, numMoney, pick, statusCell } from './business.js';
import { esc, table } from './ui.js';

const base = '/prospects';

function detailRows(rows) {
    return '<dl class="suite-register-details">' + rows.map(([label, value]) =>
        '<div><dt>' + esc(label) + '</dt><dd>' + esc(value ?? '—') + '</dd></div>').join('') + '</dl>';
}

function runDetail(page, run) {
    const path = base + '/runs/' + run.id;
    const revision = run.revision;
    const intel = run.intelligence;
    const can = key => run.actions.includes(key);
    const edit = (label, fields, endpoint, method = 'POST', extra = {}, guidance = '') =>
        page.action(label, () => page.ask(label, fields, values =>
            page.change(path + '/' + endpoint, { ...values, ...extra }, method), guidance, label));
    const reason = notes('reason', 'Reason or evidence reference', '', true);
    const actions = [
        can('evidence') && edit('Save source evidence', [
            f('source_url', 'HTTPS source URL', 'url', { value: run.source_url }),
            f('source_date', 'Source date', 'date', { value: run.source_date }),
            f('industry', 'Observed industry', 'text', { value: run.industry, required: false }),
            f('region', 'Observed region', 'text', { value: run.region, required: false }),
            notes('evidence', 'What the source establishes', run.evidence, true),
            f('business_role', 'Relevant business role', 'text', { value: intel.business_role, required: false, max: 160 }),
            f('permission_reference', 'Contact permission evidence', 'text', { value: intel.permission_reference, required: false, max: 160 }),
            pick('contact_verified', 'Business contact verified against source', [['true', 'Yes'], ['false', 'No']], String(Boolean(intel.verified))),
            pick('intent_kind', 'Intent evidence type', ['None', 'Public buying signal', 'Confirmed enquiry'], intel.intent_kind || 'None'),
            f('intent_signal', 'Observed buying signal and reference', 'text', { value: intel.intent_signal, required: false, max: 160 }),
            f('acquisition_cost', 'Acquisition cost · ' + page.currency, 'number', { min: 0, step: '0.01',
                value: run.acquisition_cost == null ? '' : run.acquisition_cost / 100, required: false, nullable: true }),
            pick('contact_allowed', 'Contact permitted under company policy', [['true', 'Yes'], ['false', 'No']], String(run.contact_allowed)),
        ], 'evidence', 'PUT', { revision }),
        can('draft') && edit('Edit draft', [
            notes('draft', 'Exact message for review', run.draft, true),
            pick('sequence', 'Review sequence', ['Single touch', 'Email then manual review', 'Call brief then manual review'], intel.sequence || 'Single touch'),
            { ...notes('call_brief', 'Sourced call brief', intel.call_brief || ''), nullable: true },
        ], 'draft', 'PUT', { revision }),
        can('route') && page.editor('Route qualified lead', 'Assign qualified lead', async () => [
            pick('owner_id', 'Lead owner', page.profile.permissions.includes('lead.assign') ?
                await page.members(row => ['owner', 'admin', 'sales_manager', 'sales'].includes(row.role)) : [[page.actor, page.profile.user.name]], page.actor),
            f('due_at', 'Qualification follow-up time', 'datetime-local', { required: false, nullable: true }),
        ], path + '/route'),
        can('submit') && edit('Request approval', [], 'submit', 'POST', { revision },
            'This links a qualified prospect to CRM. A separate reviewer must approve the exact recipient and message.'),
        can('review') && edit('Review draft', [
            pick('decision', 'Decision', ['Approve', 'Return']), reason,
        ], 'review', 'POST', { revision }, 'Review the message, recipient, source evidence and permission before deciding. Approval expires in 48 hours.'),
        can('sent') && edit('Record manual delivery', [f('delivery_reference', 'Sent-message reference')], 'sent', 'POST', { revision },
            'Use the reviewed recipient and exact message. Record delivery here after sending through your approved email account.'),
        can('deliver') && edit('Send via approved connector', [], 'deliver', 'POST', { revision },
            'Send the exact approved message to the verified recipient now.'),
        can('schedule-review') && edit('Schedule response review', [f('due_at', 'Review time', 'datetime-local')], 'schedule-review'),
        can('reply') && edit('Record reply', [
            pick('kind', 'Reply classification', ['Interested', 'Not interested', 'Opt out', 'Complaint']),
            f('evidence_reference', 'Reply reference'),
            f('due_at', 'Follow-up due time for interested replies', 'datetime-local', { required: false, nullable: true }),
        ], 'reply'),
        can('meeting') && edit('Record confirmed meeting', [
            f('title', 'Meeting title', 'text', { value: (run.company + ' discovery meeting').slice(0, 120) }),
            f('starts_at', 'Confirmed meeting time', 'datetime-local'),
            f('duration_minutes', 'Duration in minutes', 'number', { min: 1, max: 480 }),
            f('join_url', 'Confirmed meeting link', 'url'),
        ], 'meeting'),
        can('pause') && edit('Pause', [reason], 'pause', 'POST', { paused: true }),
        can('resume') && edit('Resume', [reason], 'pause', 'POST', { paused: false }),
        can('cancel') && edit('Cancel workflow', [reason], 'cancel'),
        can('opt-out') && edit('Record opt-out', [reason], 'opt-out', 'POST', {},
            'This suppresses the address for prospect workflows across the workspace.'),
    ].filter(Boolean).join('');
    const links = [
        run.crm_lead_id && page.go('Open CRM lead', 'leads/' + run.crm_lead_id),
        run.crm_followup_id && page.go('Open follow-ups', 'followups'),
        run.meeting_id && page.go('Open meetings', 'communication?tab=meetings'),
    ].filter(Boolean).join('');
    const output = page.panel(run.company, detailRows([
        ['Status', run.state + (run.paused ? ' · Paused' : '') + (run.expired ? ' · Approval needs renewal' : '')],
        ['Recipient', run.recipient], ['Qualification', run.score + '/100'],
        ['Workflow version', run.workflow_version], ['Draft revision', run.revision],
        ['Approval expires', run.expires_at ? page.stamp(run.expires_at) : '—'],
        ['Delivery reference', run.sent_reference], ['Reply', run.response_kind],
        ['Reply reference', run.response_evidence],
    ]), links + actions);
    const source = page.panel('Source and qualification', detailRows([
        ['Source URL', run.source_url || 'Awaiting source'],
        ['Source date', run.source_date || '—'], ['Industry', run.industry || '—'], ['Region', run.region || '—'],
        ['Contact permitted', run.contact_allowed ? 'Yes' : 'No'],
        ...run.checks.map(([label, passed, weight]) => [label, (passed ? weight : 0) + '/' + weight]),
        ['Evidence', run.evidence || '—'],
        ['ICP fit', intel.fit_score == null ? '—' : intel.fit_score + '%'],
        ['Intent score', intel.intent_score == null ? 'Awaiting evidence' : intel.intent_score + '/100 · ' + intel.intent_kind],
        ['Buying signal', intel.intent_signal], ['Business role', intel.business_role],
        ['Permission reference', intel.permission_reference], ['Next action', intel.next_step],
        ['Sequence', intel.sequence], ['Call brief', intel.call_brief],
    ]));
    const draft = run.draft ? page.panel('Outreach draft', '<div class="suite-panel-body"><p class="prospect-draft">' + esc(run.draft) + '</p></div>') : '';
    const history = page.records('Execution history', run.history, [
        ['Action', 'action'], ['Actor', 'actor'], ['When', row => page.stamp(row.created_at)], ['Details', 'detail'],
        ['Evidence', row => {
            const entries = Object.entries(row.evidence);
            return entries.length ? statusEvidence(entries) : '—';
        }],
    ]);
    return page.layout(output + source + draft + history, page.go('All runs', 'prospects'));
}

function statusEvidence(entries) {
    return { markup: '<details><summary>View evidence</summary><pre class="prospect-evidence">' +
        esc(JSON.stringify(Object.fromEntries(entries), null, 2)) + '</pre></details>' };
}

export async function renderProspects(page) {
    if (page.query.run && /^[\da-f-]{36}$/i.test(page.query.run)) {
        return runDetail(page, await page.fetch(base + '/runs/' + page.query.run, { offset: page.offset }));
    }
    const canReview = ['owner', 'admin', 'sales_manager'].includes(page.role);
    const queue = canReview && page.query.tab === 'review';
    const [runs, profiles, definition, metrics] = await Promise.all([
        page.fetch(base + '/runs', { offset: page.offset, review_queue: queue ? 'true' : undefined }),
        page.options(base + '/profiles'),
        page.fetch(base + '/definition'),
        page.fetch(base + '/metrics'),
    ]);
    const newProfile = canReview ?
        page.editor('New target profile', 'New target profile', [
            f('name', 'Profile name'), f('industry', 'Target industry'), f('region', 'Target region'),
            currencyField('revenue_target', 'Revenue target in ' + page.currency),
            f('exclusions', 'Excluded names, industries, regions or domains, comma separated', 'text', { required: false, max: 160 }),
            f('campaign', 'Campaign criteria', 'text', { required: false, max: 160 }),
            f('providers', 'Approved providers, comma separated', 'text', { required: false, max: 160 }),
        ], base + '/profiles') : '';
    const start = profiles.length ? page.action('Start prospect run', () => page.ask('Start prospect run', [
        pick('profile_id', 'Target profile', choiceRows(profiles, row => row.name)),
        f('company', 'Company name'), f('recipient', 'Recipient email', 'email'),
    ], async values => {
        const result = await page.change(base + '/runs', { ...values, request_id: requestId }, 'POST', '', false);
        page.ctx.navigate('prospects?run=' + encodeURIComponent(result.id));
    }, 'Use recipient details you can verify from a permitted source.', 'Start run'), true) : '';
    const requestId = crypto.randomUUID();
    const list = page.records(queue ? 'Drafts awaiting your review' : 'Prospect runs', runs, [
        ['Company', 'company'], ['Recipient', 'recipient'], ['Score', row => row.score + '/100'],
        ['Status', row => statusCell(row.state + (row.paused ? ' · Paused' : ''))],
        ['Updated', row => page.stamp(row.updated_at)],
    ], start, row => page.go('Open', 'prospects?run=' + encodeURIComponent(row.id)));
    const imports = profiles.some(row => JSON.parse(row.criteria).providers) ? importCandidates(page, profiles) : '';
    const targets = profiles.length ?
        page.panel('Target profiles', detailRows(profiles.map(row => {
            const criteria = JSON.parse(row.criteria);
            return [row.name, [row.industry, row.region, criteria.campaign && 'Campaign: ' + criteria.campaign,
                criteria.exclusions && 'Exclude: ' + criteria.exclusions, criteria.providers && 'Providers: ' + criteria.providers,
                numMoney(row.revenue_target_minor, row.currency)].filter(Boolean).join(' · ')];
        })), newProfile + imports) :
        page.panel('Target profiles', '<div class="suite-panel-body">Create a target profile to set the industry, region, and revenue goal.</div>', newProfile);
    const tabs = canReview ? page.tabs([['runs', 'All runs'], ['review', 'Approval queue']], queue ? 'review' : 'runs') : '';
    const steps = page.panel('How prospect-to-meeting works', '<ol class="prospect-steps">' +
        definition.steps.map(step => '<li>' + esc(step.name) + ' <small>' + esc(step.owner) + '</small></li>').join('') + '</ol>');
    const rate = (n, total) => total ? (100 * n / total).toFixed(1) + '%' : '—';
    const performance = page.panel('Prospect and outreach performance', detailRows([
        ['Verified-data rate', rate(metrics.verified, metrics.assessed)], ['Average ICP fit', rate(metrics.fit_average, 100)],
        ['Import duplicate rate', rate(metrics.duplicates, metrics.attempted)], ['Qualified lead rate', rate(metrics.qualified, metrics.assessed)],
        ...Object.entries(metrics.costs).map(([currency, row]) => ['Cost per costed qualified prospect · ' + currency,
            row.qualified ? numMoney(Math.round(row.cost_minor / row.qualified), currency) : '—']),
        ['Positive reply rate', rate(metrics.positive_replies, metrics.sent)], ['Meetings booked', metrics.meetings],
        ['Opt-outs', metrics.opt_outs], ['Complaints', metrics.complaints],
        ['Opportunity conversion to Won', rate(metrics.opportunities_won, metrics.opportunities_linked)],
    ]));
    return page.layout(tabs + list + targets + performance + steps, page.go('Growth agents', 'growth'));
}

function importCandidates(page, profiles) {
    const template = 'company,recipient,source_url,source_date,industry,region,business_role,evidence,permission_reference,contact_allowed,contact_verified,intent_kind,intent_signal,acquisition_cost';
    return page.action('Import approved candidates', () => {
        const requestId = crypto.randomUUID();
        return page.ask('Import approved candidates', [
            pick('profile_id', 'Target profile', choiceRows(profiles.filter(row => JSON.parse(row.criteria).providers), row => row.name)),
            f('provider', 'Approved provider name', 'text', { max: 120 }),
            { ...notes('csv_data', 'Candidate CSV', template + '\n', true), max: 50000 },
        ], async values => {
            const result = await page.change(base + '/imports', { ...values, request_id: requestId }, 'POST', '', false);
            const summary = table(['Row', 'Result', 'Prospect'], result.rows.map(row => [esc(row.row), esc(row.status),
                row.id ? '<a class="suite-textlink" href="#prospects?run=' + esc(row.id) + '">Open run</a>' : '—']));
            page.ctx.open('Import results', result.accepted + ' accepted · ' + result.duplicates + ' duplicate rows', summary +
                page.ctx.footer('Done'), () => { page.ctx.close(); return page.refresh(); });
        }, 'Use source-dated business data obtained from the named provider.', 'Import');
    });
}
