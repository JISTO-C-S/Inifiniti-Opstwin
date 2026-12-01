import { icon } from './icons.js';

export const logo = '/static/assets/infiniti-logo.jpg';
export const roles = {
    owner: 'Company Owner', admin: 'Company Admin', sales_manager: 'Sales Manager',
    sales: 'Sales User', project_manager: 'Project Manager', finance_user: 'Finance User',
    department_manager: 'Department Manager', hr_manager: 'HR Manager', inventory_manager: 'Inventory Manager',
    it_manager: 'IT Manager', employee: 'Employee',
};
export const stages = ['New', 'Contacted', 'Won', 'Lost'];
export const customerStatuses = ['Prospect', 'Active', 'Inactive'];
export const currencies = ['INR', 'USD', 'EUR', 'GBP', 'AED', 'AUD', 'CAD', 'SGD'];
export const followKinds = ['Call', 'Email', 'Meeting', 'Task'];
export const navGroups = [
    ['WORKSPACE', [['overview', 'Overview', 'layout-dashboard'], ['command', 'Command Centre', 'chart-no-axes-combined'], ['strategy', 'Business strategy', 'target'],
        ['runtime', 'Agent orchestration', 'network'], ['assistant', 'Business assistant', 'sparkle'],
        ['notices', 'Notifications', 'bell']]],
    ['CRM & DELIVERY', [['prospects', 'Prospect workflows', 'list-checks'], ['growth', 'Growth agents', 'target'], ['specialist', 'Specialist agents', 'clipboard-list'], ['leads', 'Leads', 'target'], ['customers', 'Customers', 'contact-round'],
        ['followups', 'Follow-ups', 'calendar-clock'], ['sales-orders', 'Sales orders', 'hand-coins'],
        ['projects', 'Projects', 'folder-kanban'], ['planning', 'Project planning', 'list-checks']]],
    ['FINANCE', [['finance-setup', 'Finance & Approvals', 'hand-coins'], ['finance-quotes', 'Quotations', 'clipboard-list'],
        ['finance-invoices', 'Invoices', 'hand-coins'], ['finance-vendor-bills', 'Vendor bills', 'briefcase-business'],
        ['finance-expenses', 'Expenses', 'hand-coins'], ['finance-approvals', 'Approvals', 'list-checks'],
        ['finance-ledger', 'General ledger', 'clipboard-list'], ['finance-notifications', 'Finance notifications', 'bell']]],
    ['BUSINESS', [['people', 'HR & People', 'users'], ['inventory', 'Inventory', 'briefcase-business'],
        ['workflows', 'Workflows', 'network'], ['communication', 'Communication', 'video'],
        ['registers', 'Business registers', 'clipboard-list'], ['analytics', 'Analytics', 'chart-no-axes-combined'], ['documents', 'Documents', 'clipboard-list'],
        ['it', 'IT management', 'shield-check']]],
    ['ADMINISTRATION', [['team', 'Team & access', 'users'], ['audit', 'Activity log', 'shield-check'], ['settings', 'Workspace settings', 'settings']]],
];
export const titles = Object.fromEntries(navGroups.flatMap(([, entries]) => entries.map(([key, title]) => [key, title])));
export const labels = {
    leads: 'Track opportunities from first contact through handoff.',
    customers: 'Manage customer records and their activity history.',
    followups: 'Review upcoming reminders and record completed follow-ups.',
    projects: 'View projects created from won deals and their customer details.',
    team: 'Invite employees and manage their workspace access.',
    audit: 'Review recent changes across this workspace.',
    settings: 'Manage company information, currency and time zone.',
};
export const esc = (value = '') => String(value ?? '').replace(/[&<>"']/g, char =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]));

export function avatar(name, square = false) {
    const label = (name || '?').trim().split(/\s+/).slice(0, 2).map(word => word[0]).join('').toUpperCase();
    const tone = [...label].reduce((sum, char) => sum + char.charCodeAt(0), 0) % 5;
    return `<span class="avatar tone-${tone}${square ? ' square' : ''}" aria-hidden="true">${esc(label)}</span>`;
}

export function brand() {
    return `<div class="brand"><span class="brand-mark"><img src="${logo}" alt=""></span><div><div class="brand-name">Infiniti OpsTwin</div><div class="brand-byline">Infiniti Code Technologies</div></div></div>`;
}

export function button(label, action, { glyph, look = 'secondary', data = '', disabled = false } = {}) {
    return `<button type="button" class="btn ${look}" data-action="${esc(action)}" ${data}${disabled ? ' disabled' : ''}>${glyph ? icon(glyph, 15) : ''}${esc(label)}</button>`;
}

export function iconButton(label, action, glyph, { data = '', flat = false, disabled = false } = {}) {
    return `<button type="button" class="icon-btn ${flat ? 'flat' : ''}" data-action="${esc(action)}" title="${esc(label)}" aria-label="${esc(label)}" ${data}${disabled ? ' disabled' : ''}>${icon(glyph, 16)}</button>`;
}

export function smallLink(label, action, data = '', glyph = 'arrow-right') {
    return `<button type="button" class="small-link" data-action="${esc(action)}" ${data}>${esc(label)}${icon(glyph, 13)}</button>`;
}

export function target(route) {
    return `data-route="${esc(route)}"`;
}

export function link(label, route, extra = '') {
    return `<button type="button" class="record-link" data-action="nav" ${target(route)}>${esc(label)}${extra}</button>`;
}

export function pill(status) {
    return `<span class="pill stage-${esc(status.toLowerCase())}"><span class="stage-dot"></span>${esc(status)}</span>`;
}

export function heading(title, subtitle, actions = '') {
    return `<div class="page-heading"><div><h1>${esc(title)}</h1><p>${esc(subtitle)}</p></div>${actions ? `<div class="flex-buttons">${actions}</div>` : ''}</div>`;
}

export function cardHead(title, subtitle = '', actions = '') {
    return `<div class="card-head"><div><h2>${esc(title)}</h2>${subtitle ? `<p>${esc(subtitle)}</p>` : ''}</div>${actions}</div>`;
}

export function empty(title, detail = '', glyph = 'inbox') {
    return `<div class="empty"><span class="metric-icon">${icon(glyph, 18)}</span><strong>${esc(title)}</strong>${detail ? `<p>${esc(detail)}</p>` : ''}</div>`;
}

export function table(headers, rows, missing = 'No records found') {
    if (!rows.length) return empty(missing, 'Try changing the filters or add a record.');
    return `<div class="table-scroll" tabindex="0" role="region" aria-label="Records"><table><thead><tr>${headers.map(text => `<th scope="col">${esc(text)}</th>`).join('')}</tr></thead><tbody>${rows.map(row =>
        `<tr>${row.map(cell => `<td>${cell}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}

export function cell(name, subtitle, route) {
    return `<div class="table-cell">${avatar(name, true)}<div><strong>${route ? link(name, route) : esc(name)}</strong>${subtitle ? `<small>${esc(subtitle)}</small>` : ''}</div></div>`;
}

export function pagination({ limit, offset, total }, type = 'list') {
    if (!total && !offset) return '';
    const data = n => `data-offset="${n}" data-type="${esc(type)}"`;
    return `<div class="pagination"><span>${total ? `${offset + 1}–${Math.min(offset + limit, total)} of ${total}` : '0 results'}</span>
        <div class="page-buttons">${iconButton('Previous page', 'page', 'arrow-left', { data: data(Math.max(0, offset - limit)), disabled: !offset })}
        ${iconButton('Next page', 'page', 'arrow-right', { data: data(offset + limit), disabled: offset + limit >= total })}</div></div>`;
}

export function money(minor, currency) {
    return new Intl.NumberFormat(currency === 'INR' ? 'en-IN' : 'en-GB', { style: 'currency', currency, minimumFractionDigits: 0,
        maximumFractionDigits: 2 }).format(Number(minor) / 100);
}

export function date(value, timeZone, options = {}) {
    if (!value) return '—';
    return new Intl.DateTimeFormat('en-GB', { timeZone, day: 'numeric', month: 'short', ...options }).format(new Date(value));
}

export function due(row, zone) {
    if (row.completed_at) return 'Completed';
    const value = new Date(row.due_at);
    if (value.getTime() < Date.now()) return 'Overdue';
    const today = date(Date.now(), zone);
    if (date(value, zone) === today) return 'Today';
    const tomorrow = date(Date.now() + 86_400_000, zone);
    return date(value, zone) === tomorrow ? 'Tomorrow' : date(value, zone);
}

export const kindIcons = { Call: 'phone', Email: 'mail', Meeting: 'video', Task: 'clipboard-list' };

let fieldNumber = 0;
export function field(label, name, { type = 'text', value = '', required = false, max, min, placeholder = '', wide = false, help = '', attrs = '' } = {}) {
    const id = `ui-field-${++fieldNumber}`;
    return `<label class="field${wide ? ' wide' : ''}"><span id="${id}">${esc(label)}</span>
        <input aria-labelledby="${id}" ${help ? `aria-describedby="${id}-help"` : ''} type="${type}" name="${esc(name)}" value="${esc(value)}" placeholder="${esc(placeholder)}" ${required ? 'required' : ''} ${max ? `maxlength="${max}"` : ''} ${min ? `minlength="${min}"` : ''} ${attrs}>
        ${help ? `<small id="${id}-help">${esc(help)}</small>` : ''}</label>`;
}

export function select(label, name, options, value = '', { wide = false, attrs = '' } = {}) {
    const id = `ui-field-${++fieldNumber}`;
    return `<label class="field${wide ? ' wide' : ''}"><span id="${id}">${esc(label)}</span><select aria-labelledby="${id}" name="${esc(name)}" ${attrs}>${optionsHTML(options, value)}</select></label>`;
}

export function optionsHTML(options, value = '') {
    return options.map(option => {
        const [key, label] = Array.isArray(option) ? option : [option, option];
        return `<option value="${esc(key)}"${String(key) === String(value) ? ' selected' : ''}>${esc(label)}</option>`;
    }).join('');
}

export function textarea(label, name, value = '', required = false, max = 4000) {
    const id = `ui-field-${++fieldNumber}`;
    return `<label class="field wide"><span id="${id}">${esc(label)}</span><textarea aria-labelledby="${id}" name="${esc(name)}" rows="3" maxlength="${esc(max)}" ${required ? 'required' : ''}>${esc(value)}</textarea></label>`;
}

export function followRows(items, zone, complete = false) {
    if (!items.length) return empty('No follow-ups to show', 'Scheduled reminders will appear here.', 'calendar-clock');
    return items.map((row, index) => {
        const label = due(row, zone);
        const route = row.lead_id ? `leads/${row.lead_id}` : `customers/${row.customer_id}`;
        return `<div class="follow-row">
            <span class="follow-icon ${['', 'blue', 'green', 'amber'][index % 4]}">${icon(kindIcons[row.kind], 14)}</span>
            <div class="follow-name"><strong>${link(row.title, route)}</strong><small>${esc(row.customer_name)} · ${esc(row.kind)}</small></div>
            <span class="follow-tag ${label === 'Overdue' ? 'overdue' : ''}" title="${esc(date(row.due_at, zone, { hour: 'numeric', minute: '2-digit' }))}">${esc(label)}</span>
            ${complete && !row.completed_at ? iconButton('Reschedule follow-up', 'reschedule', 'calendar-days', { data: `data-id="${esc(row.id)}"`, flat: true }) : ''}
            ${complete && !row.completed_at ? iconButton('Complete follow-up', 'complete', 'check', { data: `data-id="${esc(row.id)}"`, flat: true }) : ''}
        </div>`;
    }).join('');
}

export function leadTable(items, zone, compact = false, emptyMessage = 'No leads yet') {
    return table(compact ? ['Lead', 'Status', 'Assigned to', 'Deal value', 'Updated'] :
        ['Lead', 'Status', 'Assigned to', 'Deal value', 'Next follow-up', 'Updated'], items.map(row => {
        const data = [cell(row.title, row.customer_name, `leads/${row.id}`), pill(row.stage), esc(row.assignee_name || 'Unassigned'),
            esc(money(row.amount_minor, row.currency))];
        if (!compact) data.push(esc(date(row.next_followup_at, zone)));
        return [...data, esc(date(row.updated_at, zone))];
    }), emptyMessage);
}

export function leadPipeline(data) {
    const max = Math.max(...data.stages.map(stage => stage.count), 1);
    return `<div class="pipeline">${data.stages.map(({ stage, count }) => `<div class="pipeline-row stage-${stage.toLowerCase()}">
        <span class="pipeline-label"><span class="stage-dot"></span>${stage}</span>
        <progress value="${count}" max="${max}" aria-label="${esc(stage)} leads: ${count}"></progress>
        <span class="stage-count">${count}</span></div>`).join('')}
        <div class="pipeline-footer"><span>Open pipeline value · ${esc(data.currency)}</span><strong>${esc(money(data.open_pipeline_amount_minor, data.currency))}</strong></div></div>`;
}

export function metric(label, value, note, glyph, color, destination) {
    return `<button type="button" class="card metric" data-action="nav" ${target(destination)}>
        <div class="metric-top"><span class="metric-icon ${color}">${icon(glyph, 16)}</span>${icon('arrow-up-right', 14)}</div>
        <div class="metric-value">${esc(value)}</div><div class="metric-label">${esc(label)}</div><div class="metric-note">${esc(note)}</div></button>`;
}

export function info(entries) {
    return `<dl class="info">${entries.map(([key, value, isHTML]) => `<dt>${esc(key)}</dt><dd${key === 'Notes' || key === 'Description' ? ' class="notes"' : ''}>${isHTML ? value : esc(value || '—')}</dd>`).join('')}</dl>`;
}

export function timeline(rows, zone) {
    if (!rows.length) return empty('No activity yet', 'Updates and notes will appear here.', 'history');
    return `<ol class="timeline">${rows.map(row => `<li><span class="timeline-icon">${icon('history', 12)}</span>
        <div class="timeline-body"><strong>${esc(row.action)}</strong>${row.detail ? `<p>${esc(row.detail)}</p>` : ''}
        <small>${esc(row.actor_name)} · ${esc(date(row.created_at, zone, { hour: 'numeric', minute: '2-digit' }))}</small></div></li>`).join('')}</ol>`;
}
