import { choiceRows, f, notes, numMoney, pick, statusCell } from './business.js';
import { esc, table } from './ui.js';

const root = '/growth';
const labels = { accounts: 'Target accounts', campaigns: 'Inbound campaigns', deals: 'Deal strategy', partners: 'Channel partners' };
const salesRoles = new Set(['owner', 'admin', 'sales_manager', 'sales']);
const metricNames = {
    pipeline_minor: 'Open pipeline', won_value_minor: 'Won deal value', won: 'Won opportunities', total: 'Tracked opportunities',
    engagements: 'Recorded touches', meetings: 'Meetings', buying_group_coverage_percent: 'Buying-group coverage',
    conversion_percent: 'Conversion', traffic: 'Qualified visits', enquiries: 'Recorded enquiries', routed: 'Routed enquiries',
    spend: 'Spend', sent: 'Delivered messages', opt_out: 'Opt-outs', cost_per_lead_minor: 'Cost per routed lead',
    opt_out_percent: 'Opt-out rate', sourced_revenue_minor: 'Recorded partner-sourced revenue', incidents: 'Compliance incidents', activation_days: 'Activation days',
    qualification_percent: 'Qualification coverage', sales_cycle_days: 'Sales cycle (days)', forecast_error_percent: 'Forecast error',
    forecast_date_variance_days: 'Closed date variance (days)', margin_percent: 'Margin', handoff_complete: 'Delivery handoff', win_rate_percent: 'Win rate',
};
const moneyKeys = new Set(['spend', 'pipeline_minor', 'won_value_minor', 'cost_per_lead_minor', 'sourced_revenue_minor']);

function displayMetric(key, value, currency) {
    const format = moneyKeys.has(key) ? numMoney(value, currency) :
        typeof value === 'boolean' ? (value ? 'Complete' : 'Pending') :
        value == null ? '—' : key.endsWith('_percent') ? value + '%' : value;
    return [metricNames[key] || key, format];
}

export function detailsList(entries) {
    return '<dl class="suite-register-details">' + entries.map(([label, val]) =>
        '<div><dt>' + esc(label) + '</dt><dd class="command-answer">' + esc(val ?? '—') + '</dd></div>').join('') + '</dl>';
}

export function fieldsOf(fields, current = {}) {
    return fields.map(spec => {
        const { key, label, type, required } = spec;
        const raw = current[key];
        const value = type === 'money' && raw != null ? (raw / 100).toFixed(2) : raw ?? '';
        if (type === 'notes') return notes(key, label, value, required);
        if (type === 'select') return pick(key, label, spec.options, value, required);
        if (['count', 'score', 'money'].includes(type)) return f(key, label, 'number', {
            min: 0, max: type === 'score' ? 100 : type === 'count' ? 1000000000 : undefined,
            step: type === 'money' ? '0.01' : '1', value, required,
        });
        return f(key, label, type, { value, required, max: type === 'text' ? 120 : undefined });
    });
}

function crmChoices(page, resource) {
    return page.ctx.api('/' + resource, { query: { limit: 100, stage: resource === 'leads' ? 'Open' : undefined } });
}

function createRecord(page, kind, config) {
    return page.action('New record', async () => {
        const manager = page.profile.permissions.includes('lead.assign');
        const owners = manager ? await page.members(row => salesRoles.has(row.role)) : [];
        const inputs = [f('title', 'Record title', 'text', { max: 120 })];
        if (manager) inputs.push(pick('owner_id', 'Owner', owners, page.actor));
        if (kind === 'accounts') inputs.push(pick('customer_id', 'CRM account', choiceRows((await crmChoices(page, 'customers')).items, row => row.name)));
        if (kind === 'deals') inputs.push(pick('lead_id', 'CRM opportunity',
            choiceRows((await crmChoices(page, 'leads')).items.filter(row => row.assigned_to), row => row.title + ' · ' + row.assignee_name)));
        await page.ask('New ' + labels[kind].toLowerCase(), [...inputs, ...fieldsOf(config.fields)], async form => {
            const { title, owner_id, customer_id, lead_id, ...details } = form;
            const result = await page.change(root + '/' + kind, { title, owner_id, customer_id, lead_id, details }, 'POST', '', false);
            page.ctx.navigate(page.route({ tab: kind, record: result.id }));
        });
    }, true);
}

function eventForm(page, path, item, action, specs = []) {
    return page.action(action, () => page.ask(action, [
        f('source', action.endsWith('approval') ? 'Review and sign-off reference' : 'Source or receipt reference', 'text', { max: 120 }),
        f('observed_on', 'Source date', 'date'), ...fieldsOf(specs),
    ], ({ source, observed_on, ...details }) => page.change(path + '/log', {
        action, source, observed_on, details, revision: item.revision,
    })));
}

function addEnquiry(page, path) {
    return page.action('Route enquiry', async () => {
        const requestId = crypto.randomUUID();
        const manager = page.profile.permissions.includes('lead.assign');
        const inputs = [
            f('company', 'Company', 'text', { max: 120 }), f('recipient', 'Business email', 'email'),
            f('permission_reference', 'Permission evidence reference', 'text', { max: 120 }), f('permission_date', 'Permission date', 'date'),
            f('question', 'Enquiry summary', 'text', { max: 160, required: false }), f('followup_at', 'Follow-up time', 'datetime-local'),
        ];
        if (manager) inputs.push(pick('owner_id', 'Assign to', await page.members(row => salesRoles.has(row.role)), page.actor));
        await page.ask('Route inbound enquiry', inputs, values => page.change(path + '/enquiries', {
            ...values, owner_id: values.owner_id || page.actor, request_id: requestId,
        }), 'Record an enquiry received via an approved channel with permission to respond.');
    });
}

function addReferral(page, path) {
    return page.editor('Attribute referral', 'Attribute partner referral', async () => [
        pick('lead_id', 'CRM lead', choiceRows((await crmChoices(page, 'leads')).items, row => row.title)),
        f('source', 'Referral evidence reference', 'text', { max: 120 }), f('observed_on', 'Referral date', 'date'),
    ], path + '/referrals');
}

function actionBar(page, item, kind, path, config) {
    const editable = item.can_edit;
    let actions = editable && item.can_revise ? page.action('Revise plan', () => page.ask('Revise plan', fieldsOf(config.fields, item.details),
        details => page.change(path, { details, revision: item.revision }, 'PUT'))) : '';
    if (editable && item.targets.length) {
        actions += page.action('Advance stage', () => page.ask('Advance stage', [
            pick('target', 'Next stage', item.targets), f('reason', 'Evidence or reason', 'text', { max: 120 }),
        ], form => page.change(path + '/advance', { ...form, revision: item.revision })), true);
    }
    actions += item.review_actions.map(action => eventForm(page, path, item, action)).join('');
    if (!editable) return actions;
    if (kind === 'campaigns' && item.stage === 'Approved') {
        actions += eventForm(page, path, item, 'Publication receipt');
        if (item.connector_enabled && ['Web', 'Social'].includes(item.details.channel)) {
            actions += page.confirm('Publish via approved connector', path + '/publish', {
                target: 'Published', reason: 'Operator approved connector dispatch', revision: item.revision,
            }, 'POST', 'Send the approved content to the configured publication channel.');
        }
    }
    if (kind === 'campaigns' && ['Published', 'Optimising', 'Completed'].includes(item.stage)) actions += addEnquiry(page, path);
    if (kind === 'partners' && ['Active', 'Review'].includes(item.stage)) actions += addReferral(page, path);
    const events = Object.entries(config.actions).filter(([action]) =>
        action === 'Sourced revenue' ? ['Active', 'Review', 'Offboarded'].includes(item.stage) :
        action === 'Close actual' ? item.stage === 'Negotiation' :
        action === 'Performance' ? ['Published', 'Optimising', 'Completed'].includes(item.stage) : true);
    return actions + events.map(([action, fields]) => eventForm(page, path, item, action, fields)).join('');
}

function showBrief(page, path) {
    return page.action('Prepare review brief', async () => {
        const brief = await page.fetch(path + '/brief');
        const rows = brief.sections.map(row => [row.title, row.text + (row.source ? ' · ' + row.source + ' · ' + row.observed_on : '')]);
        rows.push(['Next stages', brief.next_steps.join(', ') || '—']);
        page.ctx.open('Review brief · ' + brief.title, brief.stage + ' · Revision ' + brief.revision,
            detailsList(rows) + page.ctx.footer('Done'), () => page.ctx.close());
    });
}

async function detail(page, kind, key, config, nav) {
    const path = root + '/' + kind + '/' + encodeURIComponent(key);
    const item = await page.fetch(path, { offset: page.offset });
    const header = page.panel(item.title, detailsList([
        ['Stage', item.stage], ['Revision', item.revision], ['Approvals for this revision', item.approvals.join(', ') || '—'],
        ...config.fields.map(({ key, label, type }) => [label,
            type === 'money' ? numMoney(item.details[key], item.currency) : item.details[key]]),
    ]), showBrief(page, path) + actionBar(page, item, kind, path, config));
    const metrics = page.panel('Performance', detailsList(Object.entries(item.metrics)
        .map(([key, value]) => displayMetric(key, value, item.currency))));
    const activities = page.records('Evidence and activity timeline', item.history, [
        ['Activity', 'action'], ['Source', row => row.details.source], ['Source date', row => row.details.observed_on],
        ['Recorded', row => page.stamp(row.created_at)],
        ['Details', row => Object.entries(row.details).filter(([key]) => !['source', 'observed_on', 'request_hash', 'request_id'].includes(key))
            .map(([key, value]) => key.replaceAll('_', ' ') + ' · ' + value).join(' / ')],
    ], '', row => row.details.lead_id && page.profile.permissions.includes('crm.write') ?
        page.go('Open lead', 'leads/' + row.details.lead_id) : '');
    const links = page.go('All ' + labels[kind].toLowerCase(), page.route({ tab: kind, record: null })) +
        (item.customer_id && page.profile.permissions.includes('crm.write') ? page.go('CRM account', 'customers/' + item.customer_id) : '') +
        (item.lead_id && page.profile.permissions.includes('crm.write') ? page.go('CRM opportunity', 'leads/' + item.lead_id) : '');
    const stakeholders = kind === 'accounts' ? page.panel('Buying group and relationships', table(
        ['Business unit', 'Role', 'Evidence status', 'Contact', 'Relationship', 'Source'],
        item.stakeholders.map(row => [esc(row.unit), esc(row.role), esc(row.certainty), esc(row.suppressed ? 'Suppressed' : row.email ?? '—'),
            esc(row.relationship), esc(row.source + ' · ' + row.observed_on)]))) : '';
    const variants = kind === 'campaigns' ? page.panel('Variant comparison', table(
        ['Variant', 'Qualified visits', 'Enquiries', 'Conversion', 'Spend'],
        Object.entries(item.variants).map(([name, row]) => [esc(name), esc(row.traffic), esc(row.enquiries),
            esc(row.traffic ? (row.enquiries * 100 / row.traffic).toFixed(1) + '%' : '—'),
            esc(numMoney(row.spend, item.currency))]))) : '';
    return page.layout(nav + header + stakeholders + metrics + variants + activities, links);
}

export async function renderGrowth(page) {
    const catalogue = await page.fetch(root + '/catalogue');
    const tabs = Object.keys(catalogue).map(key => [key, labels[key]]);
    const kind = page.tab(tabs);
    const config = catalogue[kind];
    const nav = page.tabs(tabs, kind, { record: null });
    if (page.query.record) return detail(page, kind, page.query.record, config, nav);
    const data = await page.fetch(root + '/' + kind, { offset: page.offset });
    const stageStats = table(['Stage', 'Records', 'Conversion from previous stage'],
        config.stages.map(stage => [esc(stage), esc(data.stages[stage] || 0),
            esc(data.stage_conversion?.[stage] == null ? '—' : data.stage_conversion[stage] + '%')]));
    const metrics = page.panel('Workflow summary', stageStats +
        (kind === 'deals' ? detailsList([displayMetric('win_rate_percent', data.win_rate_percent, page.currency)]) : ''));
    const editable = page.profile.permissions.includes('crm.write');
    const records = page.records(config.name, data, [
        ['Name', 'title'], ['Stage', row => statusCell(row.stage)], ['Updated', row => page.stamp(row.updated_at)],
    ], editable ? createRecord(page, kind, config) : '', row => page.go('Open', page.route({ tab: kind, record: row.id })));
    const links = editable ? page.go('Lead Generation & Outreach', 'prospects') +
        page.editor('Record unsubscribe', 'Suppress business contact', [
            f('recipient', 'Business email', 'email'), f('reason', 'Reason or source', 'text', { max: 120 }),
        ], root + '/suppression/contact') : '';
    return page.layout(nav + records + metrics, links);
}
