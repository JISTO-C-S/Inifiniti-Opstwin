import { choiceRows, f, notes, numMoney, pick, rich, statusCell } from './business.js';
import { detailsList, fieldsOf } from './business-growth.js';
import { esc, table } from './ui.js';

const root = '/specialist';
const labels = { tenders: 'Tenders & RFPs', success: 'Customer success', products: 'Products & pricing', cash: 'Cash & close' };
const manager = page => ['owner', 'admin', 'sales_manager'].includes(page.role);
const sales = row => ['owner', 'admin', 'sales_manager', 'sales'].includes(row.role);
const finance = row => ['owner', 'admin', 'finance_user'].includes(row.role);
const words = key => key.replace(/_minor$/, '').replaceAll('_', ' ').replace(/^./, letter => letter.toUpperCase());
const closed = new Set(['Won', 'Lost', 'No bid', 'Renewed', 'Churned', 'Retired', 'Closed']);

function measure(key, value, currency) {
    if (value == null) return '—';
    if (key.endsWith('_minor')) return numMoney(value, currency);
    if (key.endsWith('_percent')) return value + '%';
    if (typeof value === 'boolean') return value ? 'Yes' : 'No';
    if (typeof value === 'object') return Object.entries(value).map(([k, v]) => k + ' · ' + v).join(', ') || '—';
    return value;
}

function localDateTime(value, timezone) {
    const formatter = new Intl.DateTimeFormat('en-GB', {
        timeZone: timezone, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
    });
    const parts = Object.fromEntries(formatter.formatToParts(new Date(value)).map(part => [part.type, part.value]));
    return parts.year + '-' + parts.month + '-' + parts.day + 'T' + parts.hour + ':' + parts.minute;
}

async function formFields(page, specs, values = {}, sources = []) {
    const result = [];
    for (const spec of specs) {
        if (spec.type === 'source') result.push(pick(spec.key, spec.label, choiceRows(sources, row => row.name), values[spec.key]));
        else if (spec.type === 'member') result.push(pick(spec.key, spec.label, await page.members(sales), values[spec.key]));
        else if (spec.type === 'datetime-local') {
            const value = values[spec.key] ? localDateTime(values[spec.key], page.profile.workspace.timezone) : '';
            result.push(f(spec.key, spec.label, 'datetime-local', { value, required: spec.required }));
        } else result.push(...fieldsOf([spec], values));
    }
    return result;
}

function createRecord(page, kind, config, sources) {
    return page.action('New record', async () => {
        const fields = [f('title', 'Record title', 'text', { max: 120 })];
        if (manager(page)) fields.push(pick('owner_id', 'Record owner', await page.members(kind === 'cash' ? finance : sales), page.actor));
        if (kind === 'success') {
            const customers = await page.ctx.api('/customers', { query: { limit: 100 } });
            fields.push(pick('customer_id', 'CRM customer', choiceRows(customers.items, row => row.name)));
        }
        fields.push(...await formFields(page, config.fields, {}, sources));
        await page.ask('New ' + labels[kind].toLowerCase() + ' record', fields, async body => {
            const { title, owner_id, customer_id, ...data } = body;
            const result = await page.change(root + '/' + kind, { title, owner_id, customer_id, data }, 'POST', '', false);
            page.ctx.navigate(page.route({ tab: kind, record: result.id }));
        });
    }, true);
}

function recordEvent(page, path, item, action, specs = []) {
    return page.action(action, async () => page.ask(action, [
        f('source', 'Evidence or source reference', 'text', { max: 120 }),
        ...await formFields(page, specs),
    ], ({ source, ...data }) => page.change(path + '/log', { action, source, revision: item.revision, data })));
}

function journalForm(page, path) {
    return page.action('Draft journal', () => page.ask('Draft balanced journal', [
        f('reference', 'Journal source reference', 'text', { max: 120 }),
        f('memo', 'Memo', 'text', { max: 120 }), f('posted_on', 'Posting date', 'date'),
        notes('lines', 'Account ID, debit, credit · one line per account', '', true),
    ], ({ reference, memo, posted_on, lines }) => {
        const entries = lines.split(/\r?\n/).filter(line => line.trim()).map(line => line.split(',').map(part => part.trim()));
        if (entries.some(line => line.length !== 3)) throw new Error('Use account ID, debit and credit for every line.');
        return page.change(path + '/journals', { reference, memo, posted_on,
            lines: entries.map(([account_id, debit, credit]) => ({ account_id, debit, credit })) });
    }));
}

function eventApproval(page, path, label, endpoint, entries) {
    return page.editor(label, label, [
        pick('event_id', 'Evidence entry', choiceRows(entries, row => row.action + ' · ' + (row.data.source || row.id))),
        f('evidence', 'Decision or posting reference', 'text', { max: 120 }),
    ], path + '/' + endpoint);
}

function reviewPack(page, path) {
    return page.action('Open review pack', async () => {
        const report = await page.fetch(path + '/pack');
        const matrices = report.pack.matrix ?
            table(['Clause', 'Class', 'Requirement', 'Response', 'Annexure'], report.pack.matrix.map(row => [
                esc(row.clause), esc(row.mandatory), esc(row.requirement), esc(row.response?.draft || 'Gap'),
                esc(row.response ? row.response.filename + ' · v' + row.response.version : '—'),
            ])) : '';
        const candidates = report.requirement_candidates.length ?
            '<h3>Requirement candidates</h3><ul>' + report.requirement_candidates.map(line => '<li>' + esc(line) + '</li>').join('') + '</ul>' : '';
        const purpose = report.pack.recommendation ? [['Recommended next step', report.pack.recommendation]] : [];
        const stats = detailsList([...purpose, ...Object.entries(report.metrics)
            .map(([key, value]) => [words(key), measure(key, value, report.currency)])]);
        const json = JSON.stringify(report, null, 2);
        page.ctx.open('Review pack · ' + report.title, report.stage + ' · Revision ' + report.revision,
            stats + matrices + candidates + '<details><summary>Full evidence and plan</summary><pre class="prospect-evidence">' +
            esc(json) + '</pre></details>' + page.ctx.footer('Download JSON'), () => {
                const url = URL.createObjectURL(new Blob([json], { type: 'application/json' }));
                const link = document.createElement('a');
                link.href = url;
                link.download = 'opstwin-review-pack.json';
                link.click();
                setTimeout(() => URL.revokeObjectURL(url), 1000);
            });
    });
}

const fixedFields = {
    tenders: ['reference', 'source', 'issued', 'deadline'], success: ['contract'], products: ['sku'], cash: ['start', 'end'],
};

function recordActions(page, item, config, path) {
    const { kind, stage } = item;
    let controls = reviewPack(page, path);
    if (kind === 'tenders' && ['Ready', 'Submitted', 'Won', 'Lost'].includes(stage)) {
        controls += '<a class="btn secondary" href="/api/v1/suite' + esc(path) + '/bundle">Download submission ZIP</a>';
    }
    if (item.can_edit && item.can_revise) {
        controls += page.action('Revise plan', async () => page.ask('Revise plan',
            await formFields(page, config.fields.filter(spec => !fixedFields[kind].includes(spec.key)), item.data), data => {
                for (const key of fixedFields[kind]) data[key] = item.data[key];
                return page.change(path, { data, revision: item.revision }, 'PUT');
            }));
    }
    if (item.can_edit && item.targets.length) {
        controls += page.action('Advance stage', () => page.ask('Advance stage', [
            pick('target', 'Next stage', item.targets), f('reason', 'Evidence or reason', 'text', { max: 120 }),
        ], values => page.change(path + '/advance', { ...values, revision: item.revision })), true);
    }
    controls += item.available_approvals.map(action => recordEvent(page, path, item, action)).join('');
    if (kind === 'cash') {
        if (stage === 'Open') controls += journalForm(page, path) + bankImport(page, path);
        const pending = item.actions_pending_review.filter(row => row.actor_id !== page.actor);
        const ready = item.journals_ready.filter(row => row.actor_id !== page.actor);
        if (!closed.has(stage) && pending.length) controls += eventApproval(page, path, 'Review finance entry', 'event-approval', pending);
        if (!closed.has(stage) && ready.length) controls += eventApproval(page, path, 'Post approved journal', 'post-journal', ready);
    }
    if (kind === 'products' && item.can_finance_review && stage !== 'Retired' && item.offer_exceptions.length) {
        controls += eventApproval(page, path, 'Approve discount exception', 'event-approval', item.offer_exceptions);
    }
    for (const [action, specs] of Object.entries(config.actions)) {
        if (action === 'Discount approval') continue;
        if (action === 'Submission receipt' ? item.can_receipt :
            action === 'Response' ? item.can_respond :
            item.can_edit && evidenceAvailable(kind, stage, action) ||
            kind === 'products' && page.profile.permissions.includes('crm.write') &&
                !closed.has(stage) && ['Product signal', 'Offer draft', 'Simulation'].includes(action)) {
            controls += recordEvent(page, path, item, action, specs);
        }
    }
    return controls;
}

function evidenceAvailable(kind, stage, action) {
    if (kind === 'cash') return stage === 'Open';
    if (kind === 'tenders') {
        if (action === 'Requirement') return ['Intake', 'Bid review', 'Drafting'].includes(stage);
        if (action === 'Bid cost') return !closed.has(stage);
        return stage === 'Drafting';
    }
    if (kind === 'success') {
        if (action === 'Renewal outcome') return stage === 'Renewal';
        if (stage === 'Renewed') return ['Feedback', 'Expansion', 'Referral', 'Usage', 'Support'].includes(action);
    }
    return !closed.has(stage);
}

function bankImport(page, path) {
    return page.action('Import bank CSV', () => page.ask('Import bank CSV', [
        { ...notes('csv_data', 'Bank statement export', 'reference,date,amount,direction\n', true), max: 30000 },
    ], form => page.change(path + '/bank-import', form), 'Use exact bank references and In or Out for direction.'));
}

function sourceActions(page, source) {
    if (!manager(page) && page.actor !== source.owner_id) return '';
    const path = root + '/tender-sources/' + source.id;
    return page.editor('Log source check', 'Log source check', [
        f('evidence', 'Checked notice, result or source reference', 'text', { max: 120 }),
    ], path + '/checked') + page.action('Import notices', () => page.ask('Import authorised notices', [
        { ...notes('json', 'Source notice export (JSON)', '{"notices":[]}', true), max: 30000 },
    ], values => {
        let payload;
        try { payload = JSON.parse(values.json); }
        catch { throw new Error('Use a valid JSON notice export.'); }
        return page.change(path + '/import', payload);
    }, 'Each notice needs title, reference, issued date, deadline with offset and optional text.')) +
    (source.feed_enabled ? page.confirm('Check approved feed', path + '/sync', {}) : '');
}

function tenderSources(page, sources) {
    const actions = manager(page) ? page.editor('Authorise tender source', 'Authorise tender source', async () => [
        f('name', 'Authority or portal name', 'text', { max: 120 }), f('source_url', 'HTTPS authority URL', 'url'),
        pick('owner_id', 'Source owner', await page.members(sales), page.actor),
        f('review_days', 'Review every (days)', 'number', { min: 1, max: 90, value: 7 }),
    ], root + '/tender-sources') : '';
    return page.panel('Authorised tender sources', table(['Source', 'Check status', 'Last checked', 'Action'], sources.map(source => [
        '<a class="suite-textlink" href="' + esc(source.source_url) + '" rel="noopener noreferrer" target="_blank">' + esc(source.name) + '</a>',
        esc(source.due ? 'Review due' : 'Current'), esc(source.last_checked_at ? page.stamp(source.last_checked_at) : '—'),
        sourceActions(page, source),
    ])), actions);
}

async function ageingPanel(page) {
    if (!page.finance) return '';
    try {
        const financeData = await page.fetch(root + '/cash/ageing');
        const groups = [['current', 'Current'], ['overdue1to30', '1–30 days'], ['overdue31to60', '31–60 days'], ['overdue61plus', '61+ days']];
        return page.panel('Receivables and payables ageing · ' + financeData.asOf, table(['Ageing', 'Receivables', 'Payables'],
            groups.map(([key, label]) => [esc(label), esc(financeData.currency + ' ' + financeData.receivables[key]),
                esc(financeData.currency + ' ' + financeData.payables[key])])),
            page.go('Finance ledger', 'finance-ledger'));
    } catch (error) {
        return page.panel('Receivables and payables ageing', '<p class="suite-panel-body">' + esc(error.message) + '</p>');
    }
}

async function detail(page, kind, key, config, nav, sources) {
    const path = root + '/' + kind + '/' + encodeURIComponent(key);
    const item = await page.fetch(path, { offset: page.offset });
    const header = page.panel(item.title, detailsList([
        ['Stage', item.stage], ['Current revision', item.revision], ['Approvals', item.approvals.join(', ') || '—'],
        ...config.fields.filter(spec => spec.key !== 'text').map(spec => {
            const value = item.data[spec.key];
            return [spec.label, spec.type === 'money' ? numMoney(value, item.currency) :
                spec.type === 'datetime-local' ? page.stamp(value) : spec.type === 'source' ?
                    sources.find(source => source.id === value)?.name || value : value];
        }),
    ]), recordActions(page, item, config, path));
    const performance = page.panel('Performance and controls', detailsList(Object.entries(item.metrics)
        .map(([key, value]) => [words(key), measure(key, value, item.currency)])));
    const history = page.records('Evidence and audit trail', item.history, [
        ['Action', 'action'], ['Reference', row => row.data.source], ['Recorded', row => page.stamp(row.created_at)],
        ['Evidence', row => rich('<details><summary>View</summary><pre class="prospect-evidence">' +
            esc(JSON.stringify({ id: row.id, ...row.data }, null, 2)) + '</pre></details>')],
    ]);
    return page.layout(nav + header + performance + history, page.go('All records', page.route({ record: null })) +
        (item.customer_id ? page.go('Open CRM customer', 'customers/' + item.customer_id) : ''));
}

export async function renderSpecialist(page) {
    const catalogue = await page.fetch(root + '/catalogue');
    const tabs = Object.keys(catalogue).map(key => [key, labels[key]]);
    const kind = page.tab(tabs);
    const config = catalogue[kind];
    const nav = page.tabs(tabs, kind, { record: null, at: null });
    const sources = kind === 'tenders' ? await page.fetch(root + '/tender-sources') : [];
    if (page.query.record) return detail(page, kind, page.query.record, config, nav, sources);
    const data = await page.fetch(root + '/' + kind, { offset: page.offset });
    const allowed = kind === 'cash' || (kind === 'products' ? manager(page) : page.profile.permissions.includes('crm.write'));
    const create = allowed && (kind !== 'tenders' || sources.length) ? createRecord(page, kind, config, sources) : '';
    const records = page.records(config.name, data, [
        ['Name', 'title'], ['Stage', row => statusCell(row.stage)], ['Updated', row => page.stamp(row.updated_at)],
    ], create, row => page.go('Open', page.route({ tab: kind, record: row.id })));
    const metrics = data.metrics ? page.panel('Workflow performance', detailsList(Object.entries(data.metrics)
        .map(([key, value]) => [words(key), measure(key, value, page.currency)]))) : '';
    return page.layout(nav + records + metrics + (kind === 'tenders' ? tenderSources(page, sources) :
        kind === 'cash' ? await ageingPanel(page) : ''));
}
