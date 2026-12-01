import { button, date, empty, esc, field, heading, money, pill, select, table, textarea, target } from './ui.js';
import { renderOperations } from './business-operations.js';
import { renderWorkspace } from './business-workspace.js';
import { renderFinanceSetup, renderRegisters } from './business-registers.js';

import { renderRuntime, renderStrategy } from './business-strategy.js';
import { renderCommand } from './business-command.js';
import { renderSpecialist } from './business-specialist.js';
import { renderGrowth } from './business-growth.js';
import { renderProspects } from './business-prospects.js';

const descriptions = {
    specialist: ['Specialist agents', 'Manage tenders, customer success, product pricing and accounting operations.'],
    growth: ['Growth agents', 'Manage target accounts, inbound demand, deal strategy and channel partners.'],
    runtime: ['Agent Orchestration & Runtime', 'Plan and run approved workflows with step limits, approvals and execution traces.'],
    strategy: ['Business Strategy & Growth Intelligence', 'Connect evidence, scenarios and measurable objectives to assigned initiatives.'],
    command: ['AI Business Command Centre', 'Track KPIs, review exceptions and follow management actions to closure.'],
    prospects: ['Prospect workflows', 'Qualify prospects, review outreach and hand confirmed replies to CRM.'],
    registers: ['Business registers', 'Manage department records, reviews and deadlines.'],
    'finance-setup': ['Finance & Approvals', 'Manage invoices, expenses and approval requests.'],
    people: ['HR & People', 'Manage recruitment, employee records, attendance and payroll.'],
    planning: ['Project planning', 'Track tasks, milestones, deadlines and resource assignments.'],
    inventory: ['Inventory', 'Manage stock, suppliers, warehouses and purchase orders.'],
    'sales-orders': ['Sales orders', 'Create and track orders linked to won CRM deals.'],
    workflows: ['Workflows', 'Route approvals, assign work and notify people when records change.'],
    communication: ['Communication', 'Post to workspace channels and schedule video meetings.'],
    analytics: ['Analytics', 'Review current KPIs and a sales forecast based on confirmed orders.'],
    documents: ['Documents', 'Keep file versions, manage sharing and collect review decisions.'],
    it: ['IT management', 'Manage assets, support tickets and system heartbeat monitors.'],
    assistant: ['Business assistant', 'Ask about workspace metrics or open a module by name.'],
    notices: ['Notifications', 'See assignments, decisions and workspace updates addressed to you.'],
};

const admins = ['owner', 'admin'];
export const hrRoles = [...admins, 'hr_manager'];
export const itRoles = [...admins, 'it_manager'];

export function businessPermitted(view, profile) {
    if (!profile || !Object.hasOwn(descriptions, view)) return false;
    if (view === 'specialist') return profile.permissions.includes('crm.write') || profile.role === 'finance_user';
    if (view === 'growth') return profile.permissions.includes('crm.write') || profile.role === 'finance_user';
    if (view === 'strategy') return [...admins, 'sales_manager', 'project_manager', 'finance_user', 'department_manager'].includes(profile.role);
    if (view === 'runtime') return [...admins, 'sales_manager', 'project_manager', 'finance_user', 'department_manager',
        'hr_manager', 'inventory_manager', 'it_manager'].includes(profile.role);
    if (view === 'inventory') return [...admins, 'inventory_manager'].includes(profile.role);
    if (view === 'workflows') return admins.includes(profile.role);
    if (view === 'sales-orders' || view === 'prospects') return profile.permissions.includes('crm.write');
    return true;
}

export const isBusinessView = (view) => Object.hasOwn(descriptions, view);
export const f = (name, label, type = 'text', options = {}) => ({ name, label, type, required: true, ...options });
export const pick = (name, label, choices, value = '', required = true) =>
    f(name, label, 'select', { choices, value, required, nullable: !required });
export const notes = (name = 'notes', label = 'Notes', value = '', required = false) =>
    f(name, label, 'textarea', { value, required, wide: true });
export const currencyField = (name, label, value = '') => f(name, label, 'number', { value, min: 0, step: '0.01' });
export const choiceRows = (rows, display) => rows.map(row => [row.id, display(row)]);
export const statusCell = (value) => ({ markup: pill(value) });
export const rich = (markup) => ({ markup });
export const numMoney = (value, currency) => value == null ? '—' : money(value, currency);
export const markupLink = (label, href, external = false) => rich(
    '<a class="suite-textlink" href="' + esc(href) + '"' +
    (external ? ' target="_blank" rel="noopener noreferrer"' : '') + '>' + esc(label) + '</a>',
);

function formField(spec) {
    if (spec.type === 'select') {
        const options = [['', spec.required ? 'Choose an option' : (spec.emptyLabel || 'None')], ...spec.choices];
        return select(spec.label, spec.name, options, spec.value, { attrs: spec.required ? 'required' : '', wide: spec.wide });
    }
    if (spec.type === 'textarea') return textarea(spec.label, spec.name, spec.value, spec.required, spec.max);
    const { name, label, ...options } = spec;
    const attributes = spec.step ? [['step', spec.step]] : [];
    if (spec.type === 'number') {
        if (spec.min != null) attributes.push(['min', spec.min]);
        if (spec.max != null) attributes.push(['max', spec.max]);
        delete options.min;
        delete options.max;
    }
    const attrs = attributes.map(([key, value]) => key + '="' + esc(value) + '"').join(' ');
    return field(label, name, { ...options, attrs });
}

export async function encodedFile(file) {
    if (!file?.size || file.size > 2 * 1024 * 1024) throw new Error('Select a file between 1 byte and 2 MiB.');
    const bytes = new Uint8Array(await file.arrayBuffer());
    let binary = '';
    for (let i = 0; i < bytes.length; i += 32768) binary += String.fromCharCode(...bytes.subarray(i, i + 32768));
    return { filename: file.name, content_base64: btoa(binary) };
}

class BusinessPage {
    constructor(view, main, ctx) {
        this.view = view;
        this.main = main;
        this.ctx = ctx;
        this.query = ctx.query;
        this.profile = ctx.profile;
        this.offset = Math.min(Math.max(Number(this.query.at) || 0, 0), 1_000_000);
        this.actions = new Map();
        this.cache = new Map();
        this.pending = false;
        this.sequence = 0;
        this.main.addEventListener('click', async event => {
            const trigger = event.target.closest('[data-suite-action]');
            if (!trigger || !this.main.contains(trigger) || this.pending) return;
            this.pending = true;
            trigger.disabled = true;
            try { await this.actions.get(trigger.dataset.suiteAction)?.(); }
            catch (error) { this.ctx.toast(error.message, true); }
            finally { this.pending = false; trigger.disabled = false; }
        });
    }

    get actor() { return this.profile.user.id; }
    get role() { return this.profile.role; }
    get currency() { return this.profile.workspace.currency; }
    get admin() { return admins.includes(this.role); }
    get hr() { return hrRoles.includes(this.role); }
    get it() { return itRoles.includes(this.role); }
    get finance() { return this.ctx.finance; }

    fetch(path, query = {}) { return this.ctx.api('/suite' + path, { query }); }
    list(path) { return this.fetch(path, { offset: this.offset }); }
    stamp(value) {
        return value ? date(value, this.profile.workspace.timezone, { year: 'numeric', hour: 'numeric', minute: '2-digit' }) : '—';
    }
    tab(items) { return items.some(([key]) => key === this.query.tab) ? this.query.tab : items[0][0]; }

    route(changes) {
        const query = { ...this.query, at: undefined, ...changes };
        const valid = Object.entries(query).filter(([, value]) => value != null && value !== '');
        return this.view + (valid.length ? '?' + new URLSearchParams(valid) : '');
    }

    tabs(items, active, changes = {}) {
        return '<nav class="suite-tabs" aria-label="Sections">' + items.map(([key, label]) =>
            '<button type="button" class="suite-tab" data-action="nav" ' + target(this.route({ ...changes, tab: key })) +
            (key === active ? ' aria-current="page"' : '') + '>' + esc(label) + '</button>').join('') + '</nav>';
    }

    action(label, handler, primary = false) {
        const key = String(this.actions.size + 1);
        this.actions.set(key, handler);
        return '<button type="button" class="btn ' + (primary ? 'primary' : 'secondary') +
            '" data-suite-action="' + key + '">' + esc(label) + '</button>';
    }

    go(label, route) { return button(label, 'nav', { data: target(route) }); }

    layout(content, actions = '', subtitle = null) {
        const [name, description] = descriptions[this.view];
        return heading(name, subtitle || description, actions) + content;
    }

    panel(title, content, actions = '') {
        return '<section class="card suite-panel"><div class="suite-panel-title"><h2>' + esc(title) +
            '</h2><div class="flex-buttons">' + actions + '</div></div>' + content + '</section>';
    }

    records(title, data, columns, actions = '', rowActions = null) {
        const headers = columns.map(([label]) => label);
        const mapped = data.items.map(row => columns.map(([, key]) => {
            const value = typeof key === 'function' ? key(row) : row[key];
            return value && typeof value === 'object' && 'markup' in value ? value.markup : esc(value ?? '—');
        }));
        if (rowActions) {
            headers.push('Actions');
            data.items.forEach((row, index) => mapped[index].push('<div class="suite-row-actions">' + rowActions(row) + '</div>'));
        }
        const page = data.total > data.limit || data.offset ? '<footer class="suite-page-controls"><span>' +
            (data.total ? (data.offset + 1) + '–' + Math.min(data.offset + data.limit, data.total) + ' of ' + data.total : '0 records') +
            '</span><div class="flex-buttons">' +
            (data.offset ? this.go('Previous', this.route({ at: Math.max(0, data.offset - data.limit) })) : '') +
            (data.offset + data.limit < data.total ? this.go('Next', this.route({ at: data.offset + data.limit })) : '') +
            '</div></footer>' : '';
        return this.panel(title, table(headers, mapped) + page, actions);
    }

    async options(path) {
        if (!this.cache.has(path)) {
            const load = async () => {
                const first = await this.fetch(path);
                const result = [...first.items];
                for (let at = first.limit; at && at < first.total; at += first.limit) {
                    const more = await this.fetch(path, { offset: at });
                    result.push(...more.items);
                }
                return result;
            };
            this.cache.set(path, load());
        }
        return this.cache.get(path);
    }

    async members(filter = () => true) {
        return choiceRows((await this.options('/people-options')).filter(filter), row => row.name);
    }

    async ask(title, fields, callback, subtitle = '', submit = 'Save') {
        const details = fields.length ? '<div class="form-grid">' + fields.map(formField).join('') + '</div>' :
            '<div class="callout dialog-block">Confirm this change to continue.</div>';
        this.ctx.open(title, subtitle, details + this.ctx.footer(submit), async form => {
            const values = Object.fromEntries(new FormData(form));
            for (const spec of fields) {
                const value = values[spec.name];
                if (!value && spec.nullable) values[spec.name] = null;
                if (spec.type === 'datetime-local' && value) values[spec.name] = this.ctx.time(value);
            }
            await callback(values);
        });
    }

    async change(path, body, method = 'POST', message = 'Saved.', reload = true) {
        const response = await this.ctx.api('/suite' + path, { method, body });
        if (reload) {
            this.ctx.close();
            this.ctx.toast(message);
            if (this.main.isConnected) await this.refresh();
        }
        return response;
    }

    editor(label, title, fields, path, method = 'POST', subtitle = '', primary = true) {
        return this.action(label, async () => {
            const inputs = typeof fields === 'function' ? await fields() : fields;
            await this.ask(title, inputs, values => this.change(path, values, method), subtitle);
        }, primary);
    }

    confirm(label, path, body, method = 'POST', subtitle = '') {
        return this.action(label, () => this.ask(label, [], () => this.change(path, body, method), subtitle, label));
    }

    async refresh() {
        if (!this.main.isConnected) return;
        this.cache.clear();
        const prior = this.actions;
        this.actions = new Map();
        const current = ++this.sequence;
        try {
            const html = this.view === 'command' ? await renderCommand(this) :
                this.view === 'runtime' ? await renderRuntime(this) :
                this.view === 'strategy' ? await renderStrategy(this) :
                this.view === 'specialist' ? await renderSpecialist(this) :
                this.view === 'growth' ? await renderGrowth(this) :
                this.view === 'prospects' ? await renderProspects(this) :
                this.view === 'registers' ? await renderRegisters(this) :
                this.view === 'finance-setup' ? renderFinanceSetup(this) :
                    await renderOperations(this) ?? await renderWorkspace(this);
            if (this.main.isConnected && this.sequence === current) this.main.innerHTML = html;
        } catch (error) {
            this.actions = prior;
            if (this.main.isConnected && this.sequence === current) {
                this.main.innerHTML = this.layout('<section class="card">' + empty(error.message, '', 'circle-alert') + '</section>',
                    this.action('Refresh', () => this.refresh()));
            }
        }
    }

    async start() {
        await this.refresh();
        const automatic = this.view === 'analytics' || this.view === 'notices' ||
            (this.view === 'communication' && !!this.query.channel) || (this.view === 'it' && this.query.tab === 'monitors');
        if (!automatic) return;
        const interval = setInterval(async () => {
            if (!this.main.isConnected) { clearInterval(interval); return; }
            if (!this.ctx.dialogOpen() && !this.pending && !document.hidden) {
                this.pending = true;
                try { await this.refresh(); }
                finally { this.pending = false; }
            }
        }, this.view === 'communication' ? 5000 : 15000);
    }
}

export async function renderBusiness(view, main, context) {
    await new BusinessPage(view, main, context).start();
}
