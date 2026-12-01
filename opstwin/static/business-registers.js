import { choiceRows, f, notes, pick, statusCell } from './business.js';
import { empty, esc } from './ui.js';

const refs = ['customer', 'member', 'org-unit'];
const detailRoute = (page, area, record) => page.route({ area, record, at: undefined });
const rootFor = area => '/registers/' + area.id;

async function choicesFor(page, area, kind) {
    if (kind === 'member') return page.members();
    return choiceRows(await page.options(rootFor(area) + '/options/' + kind), item => item.name);
}

async function formFor(page, area, item) {
    const details = await Promise.all(area.fields.map(async spec => {
        const value = item?.details[spec.key] ?? '';
        const name = 'detail_' + spec.key;
        if (refs.includes(spec.kind)) return pick(name, spec.label, await choicesFor(page, area, spec.kind), value, spec.required);
        if (spec.kind === 'select') return pick(name, spec.label, spec.options.map(value => [value, value]), value, spec.required);
        const numeric = ['integer', 'money', 'score'].includes(spec.kind);
        const options = numeric ? { min: spec.kind === 'score' ? 1 : 0, max: spec.kind === 'score' ? 5 : undefined,
            step: spec.kind === 'money' ? '0.01' : '1' } : { max: spec.kind === 'text' ? 160 : undefined };
        return f(name, spec.label, numeric ? 'number' : spec.kind, { ...options, value, required: spec.required });
    }));
    return [f('title', 'Title', 'text', { value: item?.title ?? '', max: 120, wide: true }),
        f('due_on', 'Due date', 'date', { value: item?.due_on ?? '', required: false, nullable: true }),
        ...details, notes('notes', 'Notes', item?.notes ?? '')];
}

function editAction(page, area, item) {
    const label = item ? 'Edit record' : 'New ' + area.record;
    const path = rootFor(area) + (item ? '/' + item.id : '');
    return page.action(label, async () => page.ask(label, await formFor(page, area, item), async values => {
        const details = Object.fromEntries(area.fields.map(spec => [spec.key, values['detail_' + spec.key] || null]));
        const { title, due_on, notes } = values;
        const result = await page.change(path, { title, due_on, details, notes }, item ? 'PUT' : 'POST', '', false);
        page.ctx.navigate(detailRoute(page, area.id, result.id));
        page.ctx.toast('Record saved.');
    }), true);
}

async function recordDetail(page, area, id) {
    const path = rootFor(area) + '/' + id;
    const item = await page.fetch(path, { offset: page.offset });
    const fallback = new Map(await Promise.all([...new Set(area.fields.map(spec => spec.kind).filter(kind => refs.includes(kind)))]
        .map(async kind => [kind, new Map(await choicesFor(page, area, kind))])));
    const lines = area.fields.map(spec => {
        const value = item.details[spec.key];
        if (value == null) return [spec.label, '—'];
        if (refs.includes(spec.kind)) return [spec.label, fallback.get(spec.kind).get(value) || 'Unavailable'];
        return [spec.label, spec.kind === 'money' ? value + ' ' + item.currency : value];
    });
    lines.unshift(['Status', item.stage], ['Due date', item.due_on || '—']);
    lines.push(...Object.entries(item.metrics), ['Notes', item.notes || '—']);
    const info = '<dl class="suite-register-details">' + lines.map(([label, value]) =>
        '<div><dt>' + esc(label) + '</dt><dd>' + esc(value) + '</dd></div>').join('') + '</dl>';
    const actions = [item.can_edit ? editAction(page, area, item) : '', ...item.next_stages.map(stage =>
        page.action(stage, () => page.ask(stage, [notes('reason', 'Reason for this change', '', ['Rejected', 'Cancelled'].includes(stage))],
            body => page.change(path + '/transition', { ...body, stage }), '', stage)))].join('');
    const back = page.go('Back to ' + area.title, detailRoute(page, area.id, null));
    return page.layout(page.panel(item.title, info, actions) +
        page.records('Record history', item.history, [['Event', 'event'], ['By', 'actor'], ['Reason', 'reason'],
            ['Date', row => page.stamp(row.created_at)]]), back);
}

export async function renderRegisters(page) {
    const { items } = await page.fetch('/registers');
    if (!items.length) return page.layout(empty('No business registers available', '', 'clipboard-list'));
    const area = items.find(item => item.id === page.query.area) ?? items[0];
    if (page.query.record) return recordDetail(page, area, page.query.record);
    const { q, stage } = page.query;
    const data = await page.fetch(rootFor(area), { q, stage, offset: page.offset });
    const switchArea = page.action('Change register', () => page.ask('Choose a register',
        [pick('area', 'Register', choiceRows(items, item => item.title), area.id)],
        async form => page.ctx.navigate(page.route({ area: form.area, stage: null, q: null })), '', 'Open'));
    const filter = page.action('Filter records', () => page.ask('Filter ' + area.title,
        [f('q', 'Title contains', 'text', { value: q ?? '', required: false, max: 160 }),
            pick('stage', 'Status', area.stages.map(stage => [stage, stage]), stage ?? '', false)],
        async values => page.ctx.navigate(page.route({ area: area.id, ...values })), '', 'Apply'));
    return page.layout(page.records(area.title, data, [
        ['Title', 'title'],
        ['Status', row => statusCell(row.stage)],
        ['Due', row => (row.due_on ?? '—') + (row.overdue ? ' · Overdue' : '')],
        ['Updated', row => page.stamp(row.updated_at)],
    ], filter + editAction(page, area), row => page.go('Open', detailRoute(page, area.id, row.id))), switchArea);
}

export function renderFinanceSetup(page) {
    const instructions = '<p>Install Node.js 22 or 24. From the project folder, use these commands to build Finance for this checkout.</p>' +
        '<pre class="suite-setup-command">npm ci --include=dev --prefix finance\nnpm run setup --prefix finance</pre>' +
        '<p>Set <code>OPSTWIN_FINANCE_DATABASE_URL</code> to the Finance PostgreSQL connection URI in the launcher terminal. Restart OpsTwin with <code>python run.py --live --finance</code>. Finance will open with your current workspace login.</p>';
    return page.layout(page.panel('Finance is disabled on this server', '<div class="suite-panel-body">' +
        (page.admin ? instructions : '<p>Ask your workspace administrator to enable the Finance service.</p>') + '</div>'));
}
