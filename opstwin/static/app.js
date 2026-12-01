import { businessPermitted, isBusinessView, renderBusiness } from './business.js';
import { departmentOverview, financeOverview } from './workspace-overview.js';
import { icon } from './icons.js';
import {
    logo, roles, stages, customerStatuses, currencies, followKinds, navGroups, titles, labels, esc,
    avatar, brand, button, iconButton, smallLink, target, link, pill, heading, cardHead, empty, table, cell,
    pagination, money, date, due, field, select, optionsHTML, textarea, followRows, leadTable, leadPipeline,
    metric, info, timeline,
} from './ui.js';

const app = document.querySelector('#app');
const modal = document.querySelector('#modal');
const toastRegion = document.querySelector('#toast');
const state = { profile: null, config: {}, authMode: 'login', route: null, renderId: 0, listId: 0,
    query: {}, list: null, memberOffset: 0, inviteOffset: 0, sidebar: false, overdue: 0, inviteToken: '' };
const can = permission => state.profile?.permissions.includes(permission);
const crm = () => can('crm.write');
const projectAccess = () => ['project.all', 'project.assigned', 'project.own'].some(can);
const zone = () => state.profile.workspace.timezone;
const activeWorkspace = () => state.profile?.workspace.id;
const financeManagers = ['owner', 'admin', 'finance_user'];
const financeRoutes = {
    'finance-quotes': [...financeManagers, 'project_manager'],
    'finance-invoices': [...financeManagers, 'project_manager'],
    'finance-vendor-bills': [...financeManagers, 'department_manager'],
    'finance-ledger': financeManagers,
    'finance-expenses': null, 'finance-approvals': null, 'finance-notifications': null,
};
const rowData = value => `data-id="${esc(value)}"`;
const recData = (kind, key) => `${rowData(key)} data-kind="${esc(kind)}"`;
const listChoices = {
    leads: ['stage', 'assignee', 'attention'], customers: ['status'], followups: ['state'],
};
const attentionOptions = [
    ['overdue', 'Overdue follow-up', 'Open leads with a missed due date', 'clock-3', 'amber'],
    ['missing_followup', 'No follow-up booked', 'Open leads without a pending reminder', 'calendar-clock', 'blue'],
    ['unassigned', 'Unassigned leads', 'Open leads without a sales owner', 'user-round', ''],
    ['ready_for_handoff', 'Ready for handoff', 'Won deals without a project', 'folder-kanban', 'green'],
];

const visibleAttention = () => attentionOptions.filter(([key]) => key !== 'unassigned' || can('lead.assign'));
let pendingModal = null;
let toastTimer;
let filterTimer;
let hashMarker;

class ApiError extends Error {
    constructor(message, status) {
        super(message);
        this.status = status;
    }
}

async function api(path, { method = 'GET', body, query, signal, prefix = '/api/v1' } = {}) {
    const suffix = query && Object.entries(query).some(([, value]) => value !== '' && value != null) ?
        '?' + new URLSearchParams(Object.entries(query).filter(([, value]) => value !== '' && value != null)) : '';
    const headers = { Accept: 'application/json' };
    if (activeWorkspace()) headers['X-Workspace-ID'] = activeWorkspace();
    if (method !== 'GET') headers['X-OpsTwin-Request'] = '1';
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    const response = await fetch(prefix + path + suffix, {
        method, headers, body: body === undefined ? undefined : JSON.stringify(body), signal,
    });
    if (response.status === 204) return undefined;
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        const error = new ApiError(typeof data.detail === 'string' ? data.detail : typeof data.message === 'string' ? data.message : 'The server could not complete the request.', response.status);
        if (error.status === 401 && state.profile && !path.startsWith('/auth/')) {
            state.profile = null;
            state.authMode = 'login';
            if (modal.open) modal.close();
            renderAuth();
            toast('Your session ended. Sign in to continue.');
        }
        throw error;
    }
    return data;
}

function toast(message, error = false) {
    clearTimeout(toastTimer);
    toastRegion.innerHTML = `<div class="toast ${error ? 'error' : ''}">${icon(error ? 'circle-alert' : 'circle-check', 17)}<span>${esc(message)}</span></div>`;
    toastTimer = setTimeout(() => { toastRegion.textContent = ''; }, 4200);
}

function alertForm(form, message) {
    const region = form.querySelector('.form-error');
    region.textContent = message;
    region.classList.toggle('visible', Boolean(message));
}

function formFooter(verb, danger = false) {
    return `<div class="dialog-actions">${button('Cancel', 'close')}<button type="submit" class="btn ${danger ? 'danger' : 'primary'}">${esc(verb)}</button></div>`;
}

function showDialog(title, subtitle, body, submission = null, formId = 'dialog-form') {
    pendingModal = submission;
    modal.innerHTML = `<div class="dialog-head"><div><h2 id="dialog-title">${esc(title)}</h2>${subtitle ? `<p>${esc(subtitle)}</p>` : ''}</div>${iconButton('Close dialog', 'close', 'x', { flat: true })}</div>
        <div class="dialog-body">${submission ? `<form id="${formId}"><div class="form-error" role="alert"></div>${body}</form>` : body}</div>`;
    modal.setAttribute('aria-labelledby', 'dialog-title');
    if (!modal.open) modal.showModal();
}

function workspaceFields(workspace = {}) {
    return [
        field('Company name', 'organization', { value: workspace.name, required: true, max: 120, wide: true, placeholder: 'e.g. Acme Technologies' }),
        field('Time zone', 'timezone', { value: workspace.timezone ?? 'Asia/Kolkata', required: true, max: 80, help: 'IANA time zone, e.g. Asia/Kolkata' }),
        select('Currency', 'currency', currencies, workspace.currency ?? 'INR'),
    ].join('');
}

function renderAuth() {
    const mode = state.authMode;
    const invite = mode === 'invite';
    const registration = mode === 'register';
    const title = invite ? 'Join your workspace' : registration ? 'Create your workspace' : 'Sign in';
    const description = invite ? 'Use your current password if you already have an account.' :
        registration ? 'Set up your company and create your owner account.' : 'Sign in to your company workspace.';
    app.innerHTML = `<div class="gate"><aside class="gate-art">${brand()}<img class="gate-logo" src="${logo}" alt="Infiniti Code Technologies logo">
        <div class="gate-caption"><h2>From first contact to project delivery.</h2><p>Manage customers, leads and handoffs in one workspace.</p></div></aside>
        <main id="main" class="gate-main"><section class="auth-card"><div class="mobile-brand"><span class="brand-mark"><img src="${logo}" alt=""></span>Infiniti OpsTwin</div>
        <h1>${title}</h1><p>${description}</p>
        <form id="auth-form"><div class="form-error" role="alert"></div>
        ${registration ? `<div class="form-grid">${workspaceFields()}</div>` : ''}
        ${mode !== 'login' ? field(invite ? 'Name (new accounts)' : 'Your name', 'name', {
            required: registration, max: 120, attrs: 'autocomplete="name"',
        }) : ''}
        ${!invite ? field('Work email', 'email', { type: 'email', required: true, max: 254, attrs: 'autocomplete="email"' }) : ''}
        ${field('Password', 'password', { type: 'password', required: true, min: registration ? 12 : undefined, max: 128,
            attrs: `autocomplete="${registration ? 'new-password' : 'current-password'}"`,
            help: registration ? 'Use at least 12 characters.' : invite ? 'New accounts need at least 12 characters.' : '' })}
        <button type="submit" class="btn primary">${title} ${icon('arrow-right', 15)}</button></form>
        ${mode !== 'login' || state.config.allow_registration !== false ?
            `<div class="auth-switch"><button type="button" data-action="${mode === 'login' ? 'register' : 'login'}">${mode === 'login' ? 'Create a company workspace' : 'Back to sign in'}</button></div>` : ''}
        ${mode === 'login' && state.config.demo ? `<div class="auth-demo">Explore with sample data ${button('Open demo workspace', 'demo')}</div>` : ''}
        </section></main></div>`;
}

function permitted(view) {
    if (view === 'finance-setup') return !!state.profile && !state.config.finance;
    if (Object.hasOwn(financeRoutes, view)) {
        const roles = financeRoutes[view];
        return !!state.config.finance && !!state.profile && (!roles || roles.includes(state.profile.role));
    }
    if (isBusinessView(view)) return businessPermitted(view, state.profile);
    if (['leads', 'customers', 'followups'].includes(view)) return crm();
    if (view === 'projects') return projectAccess();
    if (view === 'team') return can('team.read');
    if (view === 'audit') return can('audit.read');
    return ['settings', 'overview'].includes(view);
}

function parseRoute() {
    const [raw, query = ''] = window.location.hash.slice(1).split('?');
    const [view, id] = raw.split('/');
    if (!permitted(view)) return ['overview', null, {}];
    const key = id && /^[\da-f-]{36}$/i.test(id) && ['leads', 'customers', 'projects'].includes(view) ? id : null;
    return [view, key, Object.fromEntries(new URLSearchParams(query))];
}

function navigate(destination, replace = false) {
    if (modal.open) modal.close();
    clearTimeout(filterTimer);
    const value = '#' + destination;
    if (location.hash !== value) history[replace ? 'replaceState' : 'pushState'](null, '', value);
    state.sidebar = false;
    locationChanged(true);
}

function locationChanged(force = false) {
    if (!state.profile || (!force && hashMarker === location.hash)) return;
    hashMarker = location.hash;
    const [view, id, query] = parseRoute();
    state.route = { view, id };
    state.query = { ...query, offset: 0 };
    state.memberOffset = 0;
    state.inviteOffset = 0;
    state.recordActivityOffset = 0;
    state.recordFollowupOffset = 0;
    render();
}

function setProfile(profile) {
    state.profile = profile;
    state.overdue = 0;
    navigate('overview', true);
    refreshOverdue();
}

function sideNav(view) {
    return navGroups.map(([group, entries]) => {
        const visible = entries.filter(([key]) => permitted(key));
        if (!visible.length) return '';
        return `<div class="nav-group"><p class="nav-label">${group}</p>${visible.map(([key, text, glyph]) => `<button type="button" class="nav-link" data-action="nav" ${target(key)} ${key === view ? 'aria-current="page"' : ''}>
            ${icon(glyph, 16)}<span class="nav-name">${text}</span>${key === 'followups' && state.overdue ? `<span class="nav-count">${state.overdue}</span>` : ''}</button>`).join('')}</div>`;
    }).join('');
}

function shell() {
    const { user, workspace, role } = state.profile;
    const { view, id } = state.route;
    app.innerHTML = `<div class="shell"><button type="button" class="scrim" data-action="menu" aria-label="Close navigation" tabindex="-1"></button>
        <aside class="sidebar" id="sidebar">${brand()}
        <button type="button" class="workspace-toggle" data-action="workspaces" aria-label="Switch or create workspace" title="${esc(workspace.name)}">
            <span class="workspace-mark">${icon('building-2', 16)}</span><span class="workspace-text"><span class="workspace-name">${esc(workspace.name)}</span>
            <span class="workspace-role">${esc(roles[role])}</span></span>${icon('chevrons-up-down', 14)}</button>
        <nav class="side-nav" aria-label="Main navigation">${sideNav(view)}</nav>
        <div class="side-footer">${avatar(user.name)}<span class="identity"><strong>${esc(user.name)}</strong><small>${esc(roles[role])}</small></span>
            ${iconButton('Sign out', 'logout', 'log-out', { flat: true })}</div></aside>
        <div class="app-column"><header class="topbar"><div class="crumb">
            <button class="icon-btn menu-trigger" type="button" data-action="menu" aria-label="Toggle navigation" aria-controls="sidebar" aria-expanded="false">${icon('menu', 17)}</button>
            <span class="trail-label">Workspace</span><span class="trail-arrow">${icon('chevron-right', 13)}</span>
            <strong>${esc(titles[view])}${id ? ' / Details' : ''}</strong></div>
        <div class="top-actions">${crm() ? `<button class="search-trigger" type="button" data-action="search" aria-label="Search workspace">${icon('search', 15)}<span>Search workspace</span><kbd>Ctrl K</kbd></button>
            <span class="notify${state.overdue ? ' has-due' : ''}">${iconButton('Open follow-up reminders', 'nav', 'bell', { data: target('followups?state=Open') })}</span>` : ''}
            ${avatar(user.name)}</div></header>
        <main id="main" class="content" tabindex="-1"><div class="card">${empty('Loading workspace…', '', 'clock-3')}</div></main></div></div>`;
}

function menu() {
    state.sidebar = !state.sidebar;
    document.querySelector('.sidebar').classList.toggle('open', state.sidebar);
    document.querySelector('.scrim').classList.toggle('open', state.sidebar);
    document.querySelector('.menu-trigger').setAttribute('aria-expanded', state.sidebar);
}

function setOverdue(value) {
    if (value === state.overdue) return;
    state.overdue = value;
    const nav = document.querySelector('.side-nav');
    if (nav) nav.innerHTML = sideNav(state.route.view);
    document.querySelector('.notify')?.classList.toggle('has-due', value > 0);
}

async function refreshOverdue() {
    if (!crm()) return;
    const workspace = activeWorkspace();
    try {
        const open = await api('/followups', { query: { state: 'Overdue', limit: 1 } });
        if (workspace === activeWorkspace()) setOverdue(open.total);
    } catch (error) {
        if (![401, 409].includes(error.status)) console.error(error.message);
    }
}

async function render() {
    const renderId = ++state.renderId;
    const { view, id } = state.route;
    shell();
    const main = app.querySelector('#main');
    try {
        if (view === 'overview') {
            const finance = state.config.finance ? api('/dashboard/workspace', { prefix: '/api/operations' })
                .catch(error => ({ error: error.message })) : null;
            const [core, departments] = await Promise.all([
                api('/dashboard'),
                api('/suite/workspace-overview').catch(error => ({ error: error.message })),
            ]);
            if (renderId !== state.renderId || !main.isConnected) return;
            main.innerHTML = overview(core, departments, Boolean(finance));
            setOverdue(core.overdue);
            if (finance) {
                const summary = await finance;
                if (renderId === state.renderId && main.isConnected) {
                    main.querySelector('#finance-overview').innerHTML = financeOverview(summary, permitted, zone());
                }
            }
        } else if (Object.hasOwn(financeRoutes, view)) {
            main.classList.add('finance-page');
            const params = new URLSearchParams({ tab: view.slice('finance-'.length), workspace: activeWorkspace() });
            main.innerHTML = `<iframe class="finance-frame" title="${esc(titles[view])}" src="/operations/content/?${esc(params.toString())}"></iframe>`;
        } else if (isBusinessView(view)) {
            await renderBusiness(view, main, {
                api, query: { ...state.query }, profile: state.profile, finance: state.config.finance, navigate, permitted,
                toast, footer: formFooter, open: showDialog, close: () => modal.close(),
                dialogOpen: () => modal.open, time: value => timeInZone(value, zone()),
            });
        } else if (id) {
            const section = await viewRecord(view, id);
            if (renderId === state.renderId && main.isConnected) main.innerHTML = section;
        } else if (view === 'team') {
            await renderTeam(main);
        } else if (view === 'settings') {
            main.innerHTML = settings();
        } else {
            const filters = await listFilters(view);
            if (renderId !== state.renderId || !main.isConnected) return;
            main.innerHTML = heading(titles[view], labels[view], listAction(view)) +
                `<section class="card table-panel">${filters}<div id="list-results" class="results" aria-live="polite"></div></section>`;
            await refreshList();
        }
    } catch (error) {
        if (renderId !== state.renderId || !main.isConnected) return;
        main.innerHTML = heading(titles[view], 'The page could not load.', button('Refresh page', 'refresh')) +
            `<div class="card">${empty(error.message, '', 'circle-alert')}</div>`;
    }
}

function overview(data, departments, showFinance) {
    const stamp = date(Date.now(), zone(), { weekday: 'short', year: 'numeric' });
    const greeting = `Welcome back, ${state.profile.user.name.split(/\s+/)[0]}`;
    const header = heading('Overview', 'Your workspace at a glance.', `<span class="date-chip">${icon('calendar-days', 15)}${esc(stamp)}</span>`);
    const hero = `<section class="hero"><div class="hero-art" aria-hidden="true"><span class="orbit"></span>
        <span class="hero-logo"><img src="${logo}" alt=""></span><span class="hero-spark">${icon('sparkle', 14)}</span>
        <span class="hero-spark small">${icon('sparkle', 9)}</span></div>
        <div class="hero-body"><h2>${esc(greeting)}</h2>
        <p>${crm() ? 'Keep leads, customer follow-ups and project handoffs on track.' : 'You’re signed in to your company workspace.'}</p>
        ${crm() ? button('Add lead', 'new-lead', { glyph: 'plus', look: 'hero-btn' }) : ''}</div></section>`;
    const projects = projectAccess() ?
        `<section class="card table-panel overview-section">${cardHead('Projects', 'Recently updated projects',
            smallLink('View projects', 'nav', target('projects')))}${projectTable(data.projects.items)}</section>` : '';
    const operational = departments.error ?
        `<section class="card">${empty('Business metrics could not load', departments.error, 'circle-alert')}</section>` :
        departmentOverview(departments, permitted);
    const financePanel = showFinance ? `<div id="finance-overview"><section class="overview-section">
        <h2>Finance &amp; Approvals</h2><div class="card">${empty('Loading Finance…', '', 'clock-3')}</div></section></div>` : '';
    if (!crm()) return header + hero + financePanel + projects + operational;
    const closed = data.won + data.lost;
    return header + hero + `<section class="metrics" aria-label="CRM metrics">
        ${metric('Open leads', data.open_leads, 'New and contacted', 'target', '', 'leads?stage=Open')}
        ${metric('Customers', data.customers, 'Across all customer statuses', 'users', 'blue', 'customers')}
        ${metric('Won deals', data.won, closed ? `${Math.round(data.won / closed * 100)}% of closed leads` : 'Among closed leads', 'circle-check', 'green', 'leads?stage=Won')}
        ${metric('Overdue follow-ups', data.overdue, 'Past their due date', 'clock-3', 'amber', 'followups?state=Overdue')}
        </section>${financePanel}${actionQueue(data.lead_attention)}<div class="overview-grid">
        <section class="card">${cardHead('Lead pipeline', 'Lead count by status', smallLink('View leads', 'nav', target('leads')))}${leadPipeline(data)}</section>
        <section class="card">${cardHead('Upcoming follow-ups', 'Overdue and due within the next 7 days', smallLink('View all', 'nav', target('followups?state=Open')))}
        <div class="follow-list">${followRows(data.upcoming, zone(), true)}</div></section></div>
        <section class="card table-panel">${cardHead('Recent leads', 'Most recently updated opportunities', smallLink('All leads', 'nav', target('leads')))}
        ${leadTable(data.recent, zone(), true)}</section>${projects}${operational}`;
}

function actionQueue(counts) {
    const items = visibleAttention().map(([key, title, description, glyph, color]) =>
        `<button type="button" class="queue-item" data-action="nav" ${target(`leads?attention=${key}`)}>
            <span class="metric-icon ${color}">${icon(glyph, 16)}</span>
            <span class="queue-label"><strong>${esc(title)}</strong><small>${esc(description)}</small></span>
            <span class="queue-count">${counts[key]}</span>${icon('chevron-right', 13)}
        </button>`).join('');
    return `<section class="card queue-card">${cardHead('Sales action queue')}
        <div class="queue-items">${items}</div></section>`;
}

function listAction(view) {
    if (view === 'audit') return button('Refresh activity', 'refresh', { look: 'secondary' });
    if (view === 'leads') return button('Add lead', 'new-lead', { glyph: 'plus', look: 'primary' });
    if (view === 'customers') return button('Add customer', 'new-customer', { glyph: 'plus', look: 'primary' });
    return '';
}

async function listFilters(view) {
    if (!(view in listChoices)) return '';
    const map = {
        leads: ['stage', [['', 'All statuses'], 'Open', ...stages]], customers: ['status', [['', 'All statuses'], ...customerStatuses]],
        followups: ['state', [['', 'All follow-ups'], 'Open', 'Overdue', 'Completed']],
    };
    const [key, values] = map[view];
    let people = '';
    if (view === 'leads' && can('lead.assign')) {
        const result = await api('/team/assignees');
        const choices = [['', 'All assignees'], ['unassigned', 'Unassigned'], ...result.items.map(item => [item.id, item.name])];
        people = `<select name="assignee" aria-label="Filter by assignee">${optionsHTML(choices, state.query.assignee)}</select>`;
    }
    const attention = [['', 'All action categories'], ...visibleAttention().map(([key, label]) => [key, label])];
    return `<div class="toolbar" id="list-filters">
        ${view !== 'followups' ? `<label class="search-field">${icon('search', 15)}<input type="search" name="q" maxlength="160" aria-label="Search ${esc(view)}" placeholder="Search ${esc(view)}…" value="${esc(state.query.q)}"></label>` : ''}
        <select name="${key}" aria-label="Filter by ${key === 'stage' ? 'status' : key}">${optionsHTML(values, state.query[key])}</select>${people}
        ${view === 'leads' ? `<select name="attention" aria-label="Filter by action category">${optionsHTML(attention, state.query.attention)}</select>` : ''}</div>`;
}

async function refreshList() {
    const slot = document.querySelector('#list-results');
    if (!slot) return;
    const { view } = state.route;
    const requestId = ++state.listId;
    slot.classList.add('loading');
    const query = Object.fromEntries(['q', 'offset', ...(listChoices[view] ?? [])].map(key => [key, state.query[key]]));
    try {
        const result = await api('/' + view, { query });
        if (requestId !== state.listId || !slot.isConnected) return;
        if (result.offset && result.offset >= result.total) {
            state.query.offset = Math.max(0, result.offset - result.limit);
            return refreshList();
        }
        state.list = result;
        const warning = result.finance_unavailable ? '<p class="audit-notice" role="status">Finance activity is temporarily unavailable. Showing workspace activity.</p>' : '';
        slot.innerHTML = warning + ({
            leads: () => leadTable(result.items, zone(), false, query.attention ? 'No leads in this action category' : 'No leads yet'),
            customers: () => customerTable(result.items),
            followups: () => followTable(result.items),
            projects: () => projectTable(result.items),
            audit: () => auditTable(result.items),
        })[view]() + pagination(result);
    } catch (error) {
        if (requestId === state.listId && slot.isConnected) slot.innerHTML = empty(error.message, '', 'circle-alert');
    } finally {
        if (requestId === state.listId) slot.classList.remove('loading');
    }
}

function customerTable(items) {
    return table(['Company', 'Contact', 'Email', 'Industry', 'Status', 'Record owner'], items.map(row => [
        cell(row.name, '', `customers/${row.id}`), esc(row.contact || '—'), esc(row.email || '—'),
        esc(row.industry || '—'), pill(row.status), esc(row.owner_name),
    ]), 'No customers yet');
}

function projectTable(items) {
    return table(['Project', 'Customer', 'Status', 'Project manager', 'Created'], items.map(row => [
        cell(row.name, row.lead_title, `projects/${row.id}`), esc(row.current_customer_name), pill(row.status),
        esc(row.manager_name || 'Unassigned'), esc(date(row.created_at, zone())),
    ]), 'No project handoffs yet');
}

function auditTable(items) {
    return table(['Event', 'Actor', 'Details', 'Date'], items.map(row => [
        esc(row.action), esc(row.actor_name), esc(row.detail || '—'),
        esc(date(row.created_at, zone(), { year: 'numeric', hour: 'numeric', minute: '2-digit' })),
    ]), 'No activity recorded yet');
}

function followTable(items) {
    return table(['Follow-up', 'Type', 'Due', 'Status', 'Action'], items.map(row => [
        cell(row.title, row.customer_name, row.lead_id ? `leads/${row.lead_id}` : `customers/${row.customer_id}`),
        esc(row.kind), esc(date(row.due_at, zone(), { hour: 'numeric', minute: '2-digit' })),
        pill(row.completed_at ? 'Completed' : due(row, zone()) === 'Overdue' ? 'Overdue' : 'Planned'),
        row.completed_at ? esc(row.completion_note || '—') : `<div class="flex-buttons">
            ${button('Reschedule', 'reschedule', { data: rowData(row.id), glyph: 'calendar-days' })}
            ${button('Complete', 'complete', { data: rowData(row.id), glyph: 'check' })}</div>`,
    ]), 'No follow-ups found');
}

async function viewRecord(view, id) {
    const path = `/${view}/${id}`;
    if (view === 'projects') return projectDetail(await api(path));
    const kind = view === 'leads' ? 'lead' : 'customer';
    const recordPath = `/records/${kind}/${id}`;
    const query = { limit: 10 };
    const [data, history, reminders] = await Promise.all([
        api(path), api(recordPath + '/activity', { query: { ...query, offset: state.recordActivityOffset ?? 0 } }),
        api(recordPath + '/followups', { query: { ...query, offset: state.recordFollowupOffset ?? 0 } }),
    ]);
    const key = recData(kind, id);
    const lead = kind === 'lead';
    const allowEdit = lead || can('crm.all') || data.owner_id === state.profile.user.id;
    const actions = [
        data.project_id ? button('Open project', 'nav', { glyph: 'folder-kanban', data: target(`projects/${data.project_id}`) }) : '',
        lead && data.stage === 'Won' && !data.project_id ?
            button('Create project', 'convert', { glyph: 'folder-kanban', data: key, look: 'primary' }) : '',
        lead && data.stage === 'Won' ? button('Sales orders', 'nav', { glyph: 'hand-coins', data: target('sales-orders?lead=' + data.id) }) : '',
        allowEdit ? button('Edit ' + kind, lead ? 'edit-lead' : 'edit-customer', { glyph: 'pencil', data: key }) : '',
        allowEdit ? iconButton('Delete ' + kind, 'delete-record', 'trash-2', { data: key }) : '',
    ].join('');
    const fields = lead ? [
        ['Status', pill(data.stage), true], ['Customer', link(data.customer_name, `customers/${data.customer_id}`), true],
        ['Assigned to', data.assignee_name || 'Unassigned'], ['Deal value', money(data.amount_minor, data.currency)],
        ['Source', data.source], ['Updated', date(data.updated_at, zone(), { year: 'numeric' })], ['Notes', data.notes],
    ] : [
        ['Status', pill(data.status), true], ['Contact', data.contact], ['Email', data.email], ['Phone', data.phone],
        ['Industry', data.industry], ['Record owner', data.owner_name], ['Notes', data.notes],
    ];
    return `<div class="record-heading">${smallLink(`Back to ${view}`, 'nav', target(view), 'arrow-left')}
        ${heading(lead ? data.title : data.name, lead ? data.customer_name : 'Customer record', actions)}</div>
        <div class="details-grid"><div class="left-col"><section class="card">${cardHead(lead ? 'Lead details' : 'Customer details')}
        <div class="details-pad">${info(fields)}</div></section></div>
        <div class="right-col"><section class="card">${cardHead('Follow-ups', '', button('Schedule follow-up', 'schedule', { glyph: 'plus', data: key }))}
        <div class="follow-list">${followRows(reminders.items, zone(), true)}</div>${reminders.total > reminders.limit ? pagination(reminders, 'record-followups') : ''}</section>
        <section class="card">${cardHead('Activity timeline', '', button('Add note', 'note', { glyph: 'plus', data: key }))}
        <div class="details-pad">${timeline(history.items, zone())}</div>${history.total > history.limit ? pagination(history, 'record-activity') : ''}</section></div></div>`;
}

function projectDetail(data) {
    const summary = [
        ['Status', pill(data.status), true], ['Project manager', data.manager_name || 'Unassigned'],
        ['Source lead', crm() && !data.customer_archived && !data.lead_archived ? link(data.lead_title, `leads/${data.lead_id}`) : data.lead_title, crm() && !data.customer_archived && !data.lead_archived],
        ['Deal value', money(data.amount_minor, data.currency)], ['Created', date(data.created_at, zone(), { year: 'numeric' })],
        ['Description', data.description],
    ];
    const showCustomer = crm() && !data.customer_archived;
    const customer = [
        ['Linked customer', showCustomer ? link(data.current_customer_name, `customers/${data.customer_id}`) :
            data.current_customer_name, showCustomer],
        ['Company at handoff', data.customer_name], ['Contact', data.customer_contact], ['Email', data.customer_email],
        ['Phone', data.customer_phone],
    ];
    return `<div class="record-heading">${smallLink('Back to projects', 'nav', target('projects'), 'arrow-left')}
        ${heading(data.name, 'Created from a won CRM lead.',
            button('Open project plan', 'nav', { glyph: 'list-checks', data: target('planning?project=' + data.id) }) +
            (can('lead.assign') ? button('Assign project manager', 'assign-project', { glyph: 'user-plus', data: rowData(data.id) }) : ''))}</div>
        <div class="details-grid"><section class="card">${cardHead('Project details')}<div class="details-pad">${info(summary)}</div></section>
        <section class="card">${cardHead('Customer handoff', 'Contact details captured when the project was created.',
            button('Share summary', 'handoff-summary', { glyph: 'copy', data: rowData(data.id) }))}
        <div class="details-pad">${info(customer)}</div></section></div>`;
}

async function renderTeam(main) {
    const [data, invites] = await Promise.all([
        api('/team', { query: { offset: state.memberOffset } }),
        state.memberOffset === state.inviteOffset ? null : api('/team', { query: { offset: state.inviteOffset } }),
    ]);
    const inviteData = invites ?? data;
    const roleOptions = data.role_options;
    const people = table(['Name', 'Email', 'Role', 'Access', 'Action'], data.members.map(member => [
        cell(member.name), esc(member.email), esc(roles[member.role]), pill(member.active ? 'Active' : 'Inactive'),
        roleOptions.includes(member.role) && member.id !== state.profile.user.id ?
            button('Manage', 'manage-member', { data: rowData(member.id) }) : '—',
    ]), 'No members');
    const invitations = table(['Email', 'Role', 'Status', 'Expires', 'Action'], inviteData.invitations.map(invite => {
        const pending = !invite.accepted_at && !invite.revoked_at && new Date(invite.expires_at) > new Date();
        const status = invite.accepted_at ? 'Accepted' : invite.revoked_at ? 'Revoked' : pending ? 'Pending' : 'Expired';
        return [
            esc(invite.email), esc(roles[invite.role]), pill(status), esc(date(invite.expires_at, zone(), { year: 'numeric' })),
            pending && roleOptions.includes(invite.role) ? button('Revoke', 'revoke-invite', { data: rowData(invite.id) }) : '—',
        ];
    }), 'No invitations yet');
    if (!main.isConnected) return;
    state.team = data;
    main.innerHTML = heading(titles.team, labels.team, button('Invite employee', 'new-invite', { glyph: 'user-plus', look: 'primary' })) +
        `<section class="card table-panel list-section">${cardHead('Team members')}${people}${pagination(data, 'members')}</section>
        <section class="card table-panel list-section">${cardHead('Invitations', 'Share the invitation link with the intended recipient.')}${invitations}
            ${pagination({ ...inviteData, total: inviteData.invitations_total }, 'invites')}</section>`;
}

function settings() {
    const { workspace, user, role } = state.profile;
    const settingsBody = can('workspace.manage') ? `<form id="settings-form"><div class="form-error" role="alert"></div>
        <div class="form-grid">${workspaceFields(workspace)}</div><button class="btn primary" type="submit">Save settings</button></form>` :
        `<div class="card-body">${info([['Company', workspace.name], ['Time zone', workspace.timezone], ['Currency', workspace.currency]])}</div>`;
    return heading(titles.settings, labels.settings) + `<section class="card settings-card list-section">${cardHead('Company information')}${settingsBody}</section>
        <section class="card settings-card list-section">${cardHead('Your account')}
        <div class="card-body">${info([['Name', user.name], ['Email', user.email], ['Role', roles[role]]])}</div></section>`;
}

function customerFields(data = {}, prefix = '') {
    return [
        field('Company name', prefix + 'name', { value: data.name, required: true, max: 120, wide: true }),
        field('Contact name', prefix + 'contact', { value: data.contact, max: 160 }),
        field('Work email', prefix + 'email', { value: data.email, type: 'email', max: 254 }),
        field('Phone', prefix + 'phone', { value: data.phone, type: 'tel', max: 160 }),
        field('Industry', prefix + 'industry', { value: data.industry, max: 160 }),
        select('Customer status', prefix + 'status', customerStatuses, data.status || 'Prospect'),
        textarea('Notes', prefix + 'notes', data.notes),
    ].join('');
}

function formValues(form, prefix = '') {
    const all = Object.fromEntries(new FormData(form));
    if (!prefix) return all;
    return Object.fromEntries(Object.entries(all).filter(([key]) => key.startsWith(prefix)).map(([key, value]) => [key.slice(prefix.length), value]));
}

function customerDialog(data = null) {
    showDialog(data ? 'Edit customer' : 'Add customer', 'Add the company and its primary contact.',
        `<div class="form-grid">${customerFields(data || {})}</div>${formFooter(data ? 'Save changes' : 'Add customer')}`,
        async form => {
            const saved = await api(data ? `/customers/${data.id}` : '/customers',
                { method: data ? 'PUT' : 'POST', body: formValues(form) });
            navigate(`customers/${saved.id}`);
            toast(data ? 'Customer updated.' : 'Customer added.');
        }, 'customer-form');
}

async function openLeadDialog(existing = null) {
    const [people, customers] = await Promise.all([
        can('lead.assign') ? api('/team/assignees') : { items: [] },
        existing ? { items: [] } : api('/customers', { query: { limit: 50 } }),
    ]);
    const foundAssignee = people.items.some(item => item.id === existing?.assigned_to);
    if (existing?.assigned_to && !foundAssignee && can('lead.assign')) {
        people.items.push({ id: existing.assigned_to, name: existing.assignee_name || 'Current assignee' });
    }
    const allowNew = !existing;
    const startWithCustomer = customers.items.length > 0;
    const data = existing || {};
    const peopleOptions = [['', 'Unassigned'], ...people.items.map(item => [item.id, item.name])];
    const customerOptions = [['', 'Select a customer'], ...customers.items.map(item => [item.id, item.name])];
    const assignment = can('lead.assign') ? select('Assign to', 'assigned_to', peopleOptions, data.assigned_to || '', {
        attrs: 'data-options="assignees"',
    }) : '';
    const assignmentSearch = can('lead.assign') ? field('Find a team member', 'lookup_sales', {
        type: 'search', max: 160, placeholder: 'Search names…', attrs: 'data-lookup="sales"',
    }) : '';
    const customerChoice = allowNew ? `<fieldset class="dialog-block choice-field">
        <legend>Customer</legend>${select('Customer record', 'customer_mode', [['existing', 'Use an existing customer'], ['new', 'Create a customer']], startWithCustomer ? 'existing' : 'new')}
        <div class="form-grid dialog-block" data-customer="existing">
            ${field('Find a customer', 'lookup_customer', { type: 'search', max: 160, wide: true, placeholder: 'Search company or contact…', attrs: 'data-lookup="customer"' })}
            ${select('Customer', 'customer_id', customerOptions, '', { wide: true, attrs: 'required data-options="customers"' })}
        </div><div class="form-grid dialog-block" data-customer="new">${customerFields({}, 'cust_')}</div></fieldset>` : '';
    showDialog(existing ? 'Edit lead' : 'Add lead', existing ? 'Update the deal and its stage.' : 'Capture a new opportunity and link it to a customer.',
        `<div class="form-grid">
          ${field('Lead title', 'title', { value: data.title, required: true, max: 120, wide: true })}
          ${select('Status', 'stage', data.project_id ? ['Won'] : stages, data.stage || 'New')}
          ${field(`Deal value (${data.currency || state.profile.workspace.currency})`, 'amount', {
              type: 'number', value: data.amount_minor != null ? data.amount_minor / 100 : 0, required: true, attrs: 'min="0" max="999999999999.99" step="0.01"',
          })}
          ${field('Source', 'source', { value: data.source, max: 160, placeholder: 'e.g. Referral', wide: true })}
          ${assignmentSearch}${assignment}
          ${textarea('Notes', 'notes', data.notes)}</div>${customerChoice}${formFooter(existing ? 'Save changes' : 'Add lead')}`,
        async form => {
            const entries = formValues(form);
            const { title, stage, amount, source, notes, assigned_to } = entries;
            const body = { title, stage, amount, source, notes };
            if (can('lead.assign')) body.assigned_to = assigned_to || null;
            if (allowNew) {
                if (entries.customer_mode === 'existing') body.customer_id = entries.customer_id;
                else body.customer = formValues(form, 'cust_');
            }
            const saved = await api(existing ? `/leads/${existing.id}` : '/leads',
                { method: existing ? 'PUT' : 'POST', body });
            navigate(`leads/${saved.id}`);
            toast(existing ? 'Lead updated.' : 'Lead added.');
        }, 'lead-form');
    if (allowNew) toggleCustomer(modal.querySelector('#lead-form'));
}

function toggleCustomer(form) {
    const mode = form.elements.customer_mode.value;
    form.querySelectorAll('[data-customer]').forEach(group => {
        group.hidden = group.dataset.customer !== mode;
        group.querySelectorAll('input, select, textarea').forEach(input => { input.disabled = group.hidden; });
    });
}

function tzParts(value, timezone) {
    return Object.fromEntries(new Intl.DateTimeFormat('en-CA', {
        timeZone: timezone, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
        hourCycle: 'h23',
    }).formatToParts(value).filter(part => part.type !== 'literal').map(part => [part.type, part.value]));
}

function dateTimeInput(value, timezone) {
    const { year, month, day, hour, minute } = tzParts(value, timezone);
    return `${year}-${month}-${day}T${hour}:${minute}`;
}

function timeInZone(value, timezone) {
    const reference = Date.parse(value + ':00Z');
    let instant = reference;
    for (let attempt = 0; attempt < 3; attempt++) {
        const displayed = dateTimeInput(instant, timezone);
        if (displayed === value) return new Date(instant).toISOString();
        instant += reference - Date.parse(displayed + ':00Z');
    }
    throw new Error('This local time does not exist in the workspace time zone. Choose another time.');
}

function scheduleDialog(kind, id) {
    showDialog('Schedule follow-up', `The due date uses ${zone()}.`,
        `<div class="form-grid">${field('Follow-up title', 'title', { required: true, max: 120, wide: true })}
        ${select('Type', 'kind', followKinds, 'Call')}
        ${field('Due date and time', 'due_at', { type: 'datetime-local', required: true, value: dateTimeInput(Date.now() + 3_600_000, zone()) })}
        </div>${formFooter('Schedule follow-up')}`,
        async form => {
            const values = formValues(form);
            values.due_at = timeInZone(values.due_at, zone());
            await api(`/records/${kind}/${id}/followups`, { method: 'POST', body: values });
            finish('Follow-up scheduled.');
        }, 'followup-form');
}

async function rescheduleDialog(id) {
    const reminder = await api(`/followups/${id}`);
    if (reminder.completed_at) throw new Error('This follow-up is already complete.');
    const timezone = zone();
    showDialog('Reschedule follow-up', `${reminder.title} · ${timezone}`,
        field('New due date and time', 'due_at', { type: 'datetime-local', required: true,
            value: dateTimeInput(new Date(reminder.due_at), timezone) }) + formFooter('Save new due date'),
        async form => {
            const due_at = timeInZone(formValues(form).due_at, timezone);
            await api(`/followups/${id}`, { method: 'PATCH', body: { due_at } });
            finish('Follow-up rescheduled.');
        });
}

function completeDialog(id) {
    showDialog('Complete follow-up', 'Record the outcome in the activity timeline.',
        `${textarea('Outcome (optional)', 'note')}${formFooter('Mark complete')}`,
        async form => {
            await api(`/followups/${id}/complete`, { method: 'POST', body: formValues(form) });
            finish('Follow-up completed.');
        }, 'complete-form');
}

function noteDialog(kind, id) {
    showDialog('Add activity note', 'Notes appear in the record’s activity timeline.',
        `${textarea('Note', 'note', '', true)}${formFooter('Add note')}`,
        async form => {
            await api(`/records/${kind}/${id}/activity`, { method: 'POST', body: formValues(form) });
            finish('Note added.');
        }, 'note-form');
}

async function conversionDialog(id) {
    const lead = await api(`/leads/${id}`);
    const people = can('lead.assign') ? await api('/team/assignees', { query: { purpose: 'project' } }) : { items: [] };
    showDialog('Create project from won lead', `The project will be linked to ${lead.customer_name}.`,
        `<div class="form-grid">${field('Project name', 'name', { value: lead.title, required: true, max: 120, wide: true })}
        ${can('lead.assign') ? field('Find a project manager', 'lookup_project', { type: 'search', max: 160, attrs: 'data-lookup="project"' }) +
            select('Project manager', 'manager_id', [['', 'Unassigned'], ...people.items.map(item => [item.id, item.name])],
                '', { attrs: 'data-options="managers"' }) : ''}
        ${textarea('Project brief', 'description', lead.notes)}</div>${formFooter('Create project')}`,
        async form => {
            const values = formValues(form);
            const project = await api(`/leads/${id}/convert`, { method: 'POST', body: {
                name: values.name, description: values.description, manager_id: values.manager_id || null,
            } });
            navigate(`projects/${project.id}`);
            toast('Project handoff ready.');
        }, 'project-form');
}

async function handoffSummaryDialog(id) {
    const project = await api(`/projects/${id}`);
    const fields = [
        ['Project', project.name], ['Source lead', project.lead_title], ['Company', project.customer_name],
        ['Contact', project.customer_contact], ['Email', project.customer_email], ['Phone', project.customer_phone],
        ['Deal value', money(project.amount_minor, project.currency)], ['Project manager', project.manager_name || 'Unassigned'],
    ];
    const lines = fields.filter(([, value]) => value).map(([label, value]) => `${label}: ${value}`);
    if (project.description) lines.push('', 'Project brief', project.description);
    showDialog('Project handoff summary', 'Copy the summary for a delivery handoff or project kickoff.',
        `<label class="field"><span id="handoff-text-label">Handoff text</span>
        <textarea id="handoff-text" aria-labelledby="handoff-text-label" rows="9" readonly>${esc(lines.join('\n'))}</textarea></label>
        <div class="dialog-actions">${button('Close', 'close')}${button('Copy summary', 'copy', {
            glyph: 'copy', look: 'primary', data: 'data-copy="handoff-text"',
        })}</div>`);
}

async function assignmentDialog(id) {
    const [project, people] = await Promise.all([api(`/projects/${id}`), api('/team/assignees', { query: { purpose: 'project' } })]);
    if (project.manager_id && !people.items.some(item => item.id === project.manager_id)) {
        people.items.push({ id: project.manager_id, name: project.manager_name || 'Current project manager' });
    }
    showDialog('Assign project manager', project.name,
        `<div class="form-grid">${field('Find a project manager', 'lookup_project', {
            type: 'search', max: 160, attrs: 'data-lookup="project"',
        })}${select('Project manager', 'manager_id', [['', 'Unassigned'], ...people.items.map(item => [item.id, item.name])],
            project.manager_id || '', { attrs: 'data-options="managers"' })}</div>${formFooter('Save assignment')}`,
        async form => {
            await api(`/projects/${id}/manager`, { method: 'PUT', body: { manager_id: formValues(form).manager_id || null } });
            finish('Project assignment updated.');
        }, 'project-manager-form');
}

function finish(message) {
    if (modal.open) modal.close();
    toast(message);
    render();
    refreshOverdue();
}

function workspacesDialog() {
    const entries = state.profile.workspaces.map(workspace =>
        `<button type="button" class="workspace-choice" data-action="switch" ${rowData(workspace.id)} ${workspace.id === activeWorkspace() ? 'aria-current="true" disabled' : ''}>
            <span class="workspace-mark">${icon('building-2', 15)}</span><div><strong>${esc(workspace.name)}</strong>
            <small>${esc(roles[workspace.role])}</small></div>${icon(workspace.id === activeWorkspace() ? 'check' : 'chevron-right', 16)}</button>`).join('');
    showDialog('Company workspaces', 'Choose a workspace or register another company.', entries +
        `<div class="dialog-actions">${button('Create workspace', 'create-workspace', { glyph: 'plus', look: 'primary' })}</div>`);
}

function createWorkspaceDialog() {
    showDialog('Create company workspace', 'Your account will be the owner of the new company workspace.',
        `<div class="form-grid">${workspaceFields()}</div>${formFooter('Create workspace')}`,
        async form => {
            setProfile(await api('/workspaces', { method: 'POST', body: formValues(form) }));
            toast('Workspace created.');
        }, 'workspace-form');
}

function inviteDialog() {
    const allowed = (state.team?.role_options || []).map(role => [role, roles[role]]);
    showDialog('Invite employee', 'Create a one-time link that expires in seven days.',
        `<div class="form-grid">${field('Work email', 'email', { type: 'email', required: true, max: 254, wide: true })}
        ${select('Workspace role', 'role', allowed, 'sales', { wide: true })}</div>${formFooter('Create invitation')}`,
        async form => {
            const invite = await api('/invitations', { method: 'POST', body: formValues(form) });
            const url = new URL(invite.join_path, location.origin).href;
            showDialog('Invitation ready', `Share this link with ${invite.email}.`,
                field('Invitation link', 'invite_link', { value: url, attrs: 'readonly id="invite-link"' }) +
                `<div class="dialog-actions">${button('Close', 'close')}${button('Copy link', 'copy', { glyph: 'copy', look: 'primary' })}</div>`);
            render();
        }, 'invite-form');
}

function manageMember(id) {
    const member = state.team.members.find(person => person.id === id);
    if (!member) return;
    const allowed = state.team.role_options.map(role => [role, roles[role]]);
    showDialog('Manage team member', member.name,
        `<div class="form-grid">${select('Workspace role', 'role', allowed, member.role)}
        ${select('Access', 'active', [['active', 'Active'], ['inactive', 'Inactive']], member.active ? 'active' : 'inactive')}</div>
        <div class="callout dialog-block">Deactivating access signs this employee out of this workspace and unassigns their leads and projects.</div>
        ${formFooter('Save access')}`,
        async form => {
            const values = formValues(form);
            await api(`/team/${id}`, { method: 'PUT', body: { role: values.role, active: values.active === 'active' } });
            finish('Team access updated.');
        }, 'member-form');
}

function deleteDialog(kind, id) {
    const description = kind === 'lead' ? 'This removes the lead from the CRM lists and reminder queue.' :
        'This removes the customer and their leads from the CRM lists. Existing projects retain their handoff details.';
    showDialog('Delete ' + kind, description, formFooter('Delete ' + kind, true),
        async () => {
            const type = kind === 'lead' ? 'leads' : 'customers';
            await api(`/${type}/${id}`, { method: 'DELETE' });
            navigate(type);
            refreshOverdue();
            toast(kind === 'lead' ? 'Lead deleted.' : 'Customer deleted.');
        });
}

function searchDialog() {
    showDialog('Search workspace', 'Find a lead or customer by name, contact or company.',
        field('Search leads and customers', 'global_search', {
            type: 'search', max: 160, placeholder: 'Type to search…', attrs: 'id="global-search" autocomplete="off"',
        }) + '<div class="dialog-block" id="global-results" aria-live="polite"></div>');
    modal.querySelector('#global-search').focus();
}

async function globalSearch(input) {
    const term = input.value.trim();
    const results = modal.querySelector('#global-results');
    if (!results) return;
    results.innerHTML = '';
    if (!term) return;
    try {
        const [leads, customers] = await Promise.all([
            api('/leads', { query: { q: term, limit: 5 } }), api('/customers', { query: { q: term, limit: 5 } }),
        ]);
        if (!results.isConnected || input.value.trim() !== term) return;
        const rows = [
            ...leads.items.map(row => [row.title, 'Lead · ' + row.customer_name, `leads/${row.id}`, 'target']),
            ...customers.items.map(row => [row.name, 'Customer', `customers/${row.id}`, 'contact-round']),
        ];
        results.innerHTML = rows.length ? rows.map(([name, detail, route, glyph]) =>
            `<button type="button" class="workspace-choice" data-action="nav" ${target(route)}><span class="follow-icon">${icon(glyph, 15)}</span>
            <div><strong>${esc(name)}</strong><small>${esc(detail)}</small></div>${icon('chevron-right', 14)}</button>`).join('') :
            empty('No matching records');
    } catch (error) {
        if (input.value.trim() === term) results.innerHTML = empty(error.message, '', 'circle-alert');
    }
}

const lookupTimers = new WeakMap();
function onLookup(input) {
    clearTimeout(lookupTimers.get(input));
    lookupTimers.set(input, setTimeout(async () => {
        if (!input.isConnected) return;
        const kind = input.dataset.lookup;
        const term = input.value.trim();
        const auth = kind === 'customer' ? ['customers', 'Select a customer'] :
            kind === 'project' ? ['managers', 'Unassigned'] : ['assignees', 'Unassigned'];
        const field = modal.querySelector(`[data-options="${auth[0]}"]`);
        if (!field) return;
        try {
            const data = await (kind === 'customer' ? api('/customers', { query: { q: term, limit: 50 } }) :
                api('/team/assignees', { query: { q: term, purpose: kind === 'project' ? 'project' : 'sales' } }));
            if (!field.isConnected || input.value.trim() !== term) return;
            const selected = field.value;
            const selectedLabel = field.selectedOptions[0]?.textContent;
            const choices = data.items.map(item => [item.id, item.name]);
            if (selected && !choices.some(([id]) => id === selected)) choices.unshift([selected, selectedLabel]);
            field.innerHTML = optionsHTML([['', auth[1]], ...choices], selected);
        } catch (error) {
            if (field.isConnected && input.value.trim() === term) toast(error.message, true);
        }
    }, 240));
}

async function signIn(form) {
    const data = formValues(form);
    if (state.authMode === 'invite') {
        const body = { token: state.inviteToken, name: data.name.trim() || null, password: data.password };
        setProfile(await api('/invitations/accept', { method: 'POST', body }));
        state.inviteToken = '';
        toast('You joined the workspace.');
    } else {
        const register = state.authMode === 'register';
        setProfile(await api(register ? '/auth/register' : '/auth/login', { method: 'POST', body: data }));
        if (register) toast('Workspace created.');
    }
}

async function updateSettings(form) {
    state.profile = await api('/workspace', { method: 'PUT', body: formValues(form) });
    toast('Workspace settings updated.');
    render();
}

async function dispatch(trigger) {
    const { action, route, id, kind, offset, type } = trigger.dataset;
    switch (action) {
    case 'nav': navigate(route); break;
    case 'refresh': render(); break;
    case 'menu': menu(); break;
    case 'search': searchDialog(); break;
    case 'close': modal.close(); break;
    case 'login':
    case 'register':
        state.authMode = action;
        if (state.inviteToken) {
            history.replaceState(null, '', location.pathname);
            state.inviteToken = '';
        }
        renderAuth();
        break;
    case 'demo':
        trigger.disabled = true;
        try { setProfile(await api('/auth/demo', { method: 'POST' })); }
        finally { trigger.disabled = false; }
        break;
    case 'logout':
        await api('/auth/logout', { method: 'POST' });
        state.profile = null;
        state.authMode = 'login';
        state.renderId++;
        history.replaceState(null, '', location.pathname);
        renderAuth();
        toast('Signed out.');
        break;
    case 'workspaces': workspacesDialog(); break;
    case 'create-workspace': createWorkspaceDialog(); break;
    case 'switch':
        setProfile(await api('/workspaces/switch', { method: 'POST', body: { organization_id: id } }));
        toast('Workspace switched.');
        break;
    case 'new-invite': inviteDialog(); break;
    case 'manage-member': manageMember(id); break;
    case 'revoke-invite':
        showDialog('Revoke invitation', 'The recipient will no longer be able to join using this link.', formFooter('Revoke invitation', true),
            async () => {
                await api(`/invitations/${id}`, { method: 'DELETE' });
                finish('Invitation revoked.');
            });
        break;
    case 'copy': {
        const input = modal.querySelector(`#${trigger.dataset.copy || 'invite-link'}`);
        input.select();
        if (navigator.clipboard) {
            try {
                await navigator.clipboard.writeText(input.value);
                trigger.textContent = 'Copied';
                break;
            } catch { /* The link remains selected for manual copying. */ }
        }
        trigger.textContent = 'Press Ctrl+C to copy';
        break;
    }
    case 'new-customer': customerDialog(); break;
    case 'edit-customer': customerDialog(await api(`/customers/${id}`)); break;
    case 'new-lead': await openLeadDialog(); break;
    case 'edit-lead': await openLeadDialog(await api(`/leads/${id}`)); break;
    case 'schedule': scheduleDialog(kind, id); break;
    case 'reschedule': await rescheduleDialog(id); break;
    case 'complete': completeDialog(id); break;
    case 'note': noteDialog(kind, id); break;
    case 'delete-record': deleteDialog(kind, id); break;
    case 'convert': await conversionDialog(id); break;
    case 'handoff-summary': await handoffSummaryDialog(id); break;
    case 'assign-project': await assignmentDialog(id); break;
    case 'page':
        if (type === 'list') {
            state.query.offset = Number(offset);
            refreshList();
        } else {
            const key = { members: 'memberOffset', invites: 'inviteOffset', 'record-activity': 'recordActivityOffset',
                'record-followups': 'recordFollowupOffset' }[type];
            state[key] = Number(offset);
            render();
        }
        break;
    }
}

document.addEventListener('click', event => {
    const trigger = event.target.closest('[data-action]');
    if (trigger && !trigger.disabled) dispatch(trigger).catch(error => toast(error.message, true));
});

document.addEventListener('submit', async event => {
    const form = event.target;
    if (!app.contains(form) && !modal.contains(form)) return;
    event.preventDefault();
    const submission = form.id === 'auth-form' ? signIn : form.id === 'settings-form' ? updateSettings : pendingModal;
    if (!submission || form.dataset.busy) return;
    const submit = event.submitter || form.querySelector('[type=submit]');
    form.dataset.busy = 'true';
    if (submit) submit.disabled = true;
    alertForm(form, '');
    try { await submission(form); }
    catch (error) {
        if (form.isConnected) alertForm(form, error.message);
    } finally {
        delete form.dataset.busy;
        if (submit) submit.disabled = false;
    }
});

document.addEventListener('input', event => {
    const input = event.target;
    if (input.matches('#list-filters input[name=q]')) {
        state.query.q = input.value;
        state.query.offset = 0;
        clearTimeout(filterTimer);
        filterTimer = setTimeout(refreshList, 220);
    } else if (input.matches('#global-search')) {
        clearTimeout(filterTimer);
        filterTimer = setTimeout(() => globalSearch(input), 220);
    } else if (input.matches('[data-lookup]')) onLookup(input);
});

document.addEventListener('change', event => {
    const input = event.target;
    if (input.matches('#list-filters select')) {
        state.query[input.name] = input.value;
        state.query.offset = 0;
        clearTimeout(filterTimer);
        refreshList();
    } else if (input.matches('#lead-form [name=customer_mode]')) toggleCustomer(input.form);
});

document.addEventListener('keydown', event => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k' && crm() && !modal.open) {
        event.preventDefault();
        searchDialog();
    }
    if (event.key === 'Escape' && state.sidebar && !modal.open) menu();
});
window.addEventListener('popstate', () => locationChanged());
window.addEventListener('hashchange', () => locationChanged());
document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') refreshOverdue();
});
setInterval(refreshOverdue, 60_000);
setInterval(() => {
    const slot = document.querySelector('#list-results');
    if (state.profile && state.route?.view === 'audit' && !state.query.offset &&
        !modal.open && document.visibilityState === 'visible' && slot && !slot.classList.contains('loading')) {
        refreshList();
    }
}, 15_000);

async function init() {
    try {
        state.config = await api('/config');
        const hash = new URLSearchParams(location.hash.slice(1));
        if (hash.has('invite')) {
            state.inviteToken = hash.get('invite');
            state.authMode = 'invite';
            renderAuth();
            return;
        }
        try {
            state.profile = await api('/me');
            locationChanged(true);
            refreshOverdue();
        } catch (error) {
            if (error.status !== 401) throw error;
            renderAuth();
        }
    } catch (error) {
        app.innerHTML = `<main id="main" class="splash"><strong>Infiniti OpsTwin could not start.</strong><p>${esc(error.message)}</p><a href="/">Reload</a></main>`;
    }
}
init();
