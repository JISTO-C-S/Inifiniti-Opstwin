import { button, esc, field, money } from './ui.js';
import { choiceRows, encodedFile, f, markupLink, notes, numMoney, pick, rich, statusCell } from './business.js';

const actions = (...values) => values.filter(Boolean).join(' ');
const stat = row => statusCell(row.status);
const clipped = text => rich('<span class="suite-text">' + esc(text || '—') + '</span>');

async function workflows(page) {
    const tabs = [['rules', 'Rules'], ['runs', 'Run history']];
    const section = page.tab(tabs);
    const path = '/workflows/' + section;
    const data = await page.list(path);
    let panel;
    if (section === 'rules') {
        const names = new Map(await page.members());
        const ruleFields = async (row = {}) => [
            f('title', 'Rule name', 'text', { value: row.title }),
            pick('event', 'Trigger', ['Project created', 'Sales order confirmed', 'Purchase submitted',
                'Document submitted', 'IT ticket opened'], row.event),
            pick('action', 'Action', ['Notify', 'Assign project task', 'Route approval'], row.action),
            pick('recipient_id', 'Assignee or reviewer', await page.members(), row.recipient_id),
        ];
        const guidance = 'Task assignment supports project creation and sales confirmation. Review routing supports purchases and documents.';
        const create = page.editor('Create rule', 'Create workflow rule', () => ruleFields(), path, 'POST', guidance);
        panel = page.records('Workflow rules', data, [['Rule', 'title'], ['Trigger', 'event'], ['Action', 'action'],
            ['Recipient', row => names.get(row.recipient_id)], ['State', row => statusCell(row.active ? 'Active' : 'Paused')]],
        create, row => actions(page.editor('Edit', 'Edit workflow rule', () => ruleFields(row), path + '/' + row.id, 'PUT', guidance, false),
            page.confirm(row.active ? 'Pause' : 'Enable', path + '/' + row.id, { active: !row.active }, 'PATCH')));
    } else {
        const rules = new Map((await page.options('/workflows/rules')).map(row => [row.id, row.title]));
        panel = page.records('Workflow run history', data, [['Rule', row => rules.get(row.rule_id)], ['Trigger', 'event'],
            ['Result', 'outcome'], ['Time', row => page.stamp(row.created_at)]]);
    }
    return page.layout(page.tabs(tabs, section) + panel);
}

async function communication(page) {
    const tabs = [['channels', 'Team chat'], ['meetings', 'Video meetings']];
    const section = page.tab(tabs);
    const prefix = '/communication/';
    const navigation = page.tabs(tabs, section, { channel: undefined });
    if (section === 'meetings') {
        const path = prefix + 'meetings';
        const data = await page.list(path);
        const members = new Map(await page.members());
        const create = page.editor('Schedule meeting', 'Schedule video meeting', [f('title', 'Meeting title'),
            f('starts_at', 'Starts at', 'datetime-local'), f('duration_minutes', 'Minutes', 'number', { min: 1, value: 30 }),
            f('join_url', 'Existing video link', 'url', { required: false, wide: true, help: 'Leave blank to create a Jitsi room link.' }),
        ], path, 'POST', 'The start time uses your workspace time zone.');
        return page.layout(navigation + page.records('Meeting schedule', data, [['Title', 'title'], ['Host', row => members.get(row.host_id)],
            ['Starts', row => page.stamp(row.starts_at)], ['Minutes', 'duration_minutes'],
            ['Status', row => statusCell(row.cancelled ? 'Cancelled' : 'Scheduled')]], create, row => actions(
            !row.cancelled && markupLink('Join meeting', row.join_url, true).markup,
            !row.cancelled && (page.admin || row.host_id === page.actor) && page.confirm('Cancel meeting', path + '/' + row.id + '/cancel'))));
    }
    if (!page.query.channel) {
        const path = prefix + 'channels';
        const data = await page.list(path);
        const canCreate = page.admin || page.role === 'department_manager';
        const create = canCreate ? page.editor('Create channel', 'Create a team channel', [f('name', 'Channel name'),
            notes('description', 'Description')], path, 'POST', 'Channels are visible to all members of this workspace.') : '';
        return page.layout(navigation + page.records('Workspace chat channels', data, [['Channel', 'name'], ['Description', 'description']],
            create, row => page.go('Open chat', page.route({ channel: row.id, tab: 'channels' }))));
    }
    const channel = (await page.options(prefix + 'channels')).find(item => item.id === page.query.channel);
    if (!channel) throw new Error('Channel not found in this workspace.');
    const path = prefix + 'channels/' + channel.id + '/messages';
    const data = await page.list(path);
    const compose = page.editor('Write message', 'Write a message', [notes('body', 'Message', '', true)], path, 'POST', channel.name);
    return page.layout(navigation + page.records(channel.name, data, [['From', 'author'], ['Message', row => clipped(row.body)],
        ['Sent', row => page.stamp(row.created_at)]], compose), page.go('All channels', 'communication?tab=channels'));
}

async function documents(page) {
    const path = '/documents';
    const upload = (item) => page.action(item ? 'Upload version' : 'Upload document', () =>
        page.ask(item ? 'Upload a new version' : 'Upload document',
            [...(item ? [] : [f('title', 'Document title')]), f('file', 'File', 'file', { wide: true })],
            async values => {
                const file = await encodedFile(values.file);
                await page.change(path + '/content', {
                    ...file, title: item?.title || values.title, document_id: item?.id || null,
                });
            }, 'Select a local file up to 2 MiB.', 'Upload'), true);

    if (!page.query.document) {
        const data = await page.list(path);
        const names = new Map(await page.members());
        return page.layout(page.records('Document library', data, [['Document', 'title'],
            ['Owner', row => names.get(row.owner_id)], ['Added', row => page.stamp(row.created_at)]],
        upload(), row => page.go('Open document', page.route({ document: row.id }))));
    }
    const folder = path + '/' + encodeURIComponent(page.query.document);
    const data = await page.list(folder + '/versions');
    const item = data.document;
    const own = item.owner_id === page.actor;
    const names = new Map(await page.members());
    const share = own ? page.editor('Share', 'Share document', async () => [
        pick('user_id', 'Workspace member', await page.members(row => row.id !== page.actor)),
    ], folder + '/shares', 'POST', 'The member can read this document and its versions.', false) : '';
    const history = page.records(item.title, data, [['Version', 'version'], ['Filename', 'filename'], ['Bytes', 'size_bytes'],
        ['Status', stat], ['Reviewer', row => names.get(row.reviewer_id)], ['Decision reason', 'decision_reason'],
        ['Uploaded', row => page.stamp(row.created_at)]], actions(own && upload(item), share), row => {
        const version = folder + '/versions/' + row.version;
        const download = markupLink('Download', '/api/v1/suite' + version + '/download').markup;
        const submit = own && row.status === 'Draft' ? page.editor('Request review', 'Request document review', async () => [
            pick('reviewer_id', 'Reviewer', await page.members(person => person.id !== page.actor), '', false),
        ], version + '/submit', 'POST', 'A workflow rule can select the reviewer automatically.', false) : '';
        const review = row.reviewer_id === page.actor && row.status === 'In review' ? page.editor('Decide', 'Review document version',
            [pick('decision', 'Decision', ['Approved', 'Rejected']), notes('reason', 'Decision reason', '', true)], version + '/decision',
            'POST', 'Download and review this version before recording a decision.', false) : '';
        return actions(download, submit, review);
    });
    const shares = own && data.shares.length ? page.panel('Shared with', '<div class="suite-chips">' +
        data.shares.map(user => '<span class="suite-chip">' + esc(user.name) + page.confirm('Revoke', folder + '/shares/' + user.id,
            undefined, 'DELETE', 'This removes the member’s direct share.') + '</span>').join('') + '</div>') : '';
    return page.layout(history + shares, page.go('All documents', 'documents'));
}

async function it(page) {
    const tabs = [['tickets', 'Support tickets'], ['assets', 'Assets']];
    if (page.it) tabs.push(['monitors', 'Monitoring']);
    const section = page.tab(tabs);
    const path = '/it/' + section;
    const data = await page.list(path);
    const names = new Map(await page.members());
    let panel;
    if (section === 'tickets') {
        const assets = await page.options('/it/assets');
        const assetNames = new Map(assets.map(row => [row.id, row.asset_tag + ' · ' + row.name]));
        const create = page.editor('Open ticket', 'Open an IT support ticket', [
            f('title', 'Issue title'), pick('priority', 'Priority', ['Low', 'Normal', 'High', 'Urgent'], 'Normal'),
            pick('asset_id', 'Related asset', [...assetNames], '', false), notes('details', 'Issue details'),
        ], path);
        panel = page.records('Support tickets', data, [['Ticket', 'title'], ['Priority', 'priority'],
            ['Asset', row => assetNames.get(row.asset_id)], ['Requester', row => names.get(row.requester_id)],
            ['Assignee', row => names.get(row.assignee_id)], ['Status', stat], ['Details', row => clipped(row.details)]],
        create, row => page.it ? page.editor('Manage', 'Manage ticket', async () => [
            pick('status', 'Status', ['Open', 'In progress', 'Resolved', 'Closed'], row.status),
            pick('assignee_id', 'IT assignee', await page.members(user => ['owner', 'admin', 'it_manager'].includes(user.role)),
                row.assignee_id || '', false),
        ], path + '/' + row.id, 'PATCH', '', false) : row.status === 'Resolved' && row.requester_id === page.actor ?
            page.confirm('Close', path + '/' + row.id, { status: 'Closed' }, 'PATCH') : '');
    } else if (section === 'assets') {
        const fields = async (row = {}) => [
            f('asset_tag', 'Asset tag', 'text', { value: row.asset_tag }), f('name', 'Asset name', 'text', { value: row.name }),
            f('category', 'Category', 'text', { value: row.category }),
            f('serial_number', 'Serial number', 'text', { value: row.serial_number, required: false }),
            pick('status', 'Status', ['Available', 'Assigned', 'Maintenance', 'Retired'], row.status || 'Available'),
            pick('assignee_id', 'Assigned to', await page.members(), row.assignee_id || '', false),
        ];
        panel = page.records('IT assets', data, [['Asset tag', 'asset_tag'], ['Name', 'name'], ['Category', 'category'],
            ['Serial number', 'serial_number'], ['Status', stat], ['Assigned to', row => names.get(row.assignee_id)]],
        page.it ? page.editor('Add asset', 'Add asset', () => fields(), path) : '',
        page.it ? row => page.editor('Edit', 'Edit asset', () => fields(row), path + '/' + row.id, 'PUT', '', false) : null);
    } else {
        const configure = async (url, values) => {
            const response = await page.change(url, values, 'POST', '', false);
            page.ctx.close();
            await page.refresh();
            if (!page.main.isConnected) return;
            page.ctx.open('Heartbeat credentials', 'Copy this token before closing. Rotating it invalidates the previous token.',
                field('Endpoint', 'endpoint', { value: location.origin + response.path, wide: true, attrs: 'readonly' }) +
                field('X-OpsTwin-Heartbeat token', 'token', { value: response.token, wide: true, attrs: 'readonly' }) +
                '<div class="dialog-actions">' + button('Close', 'close') + '</div>');
        };
        const add = page.action('Add monitor', () => page.ask('Add a heartbeat monitor', [f('name', 'System name'),
            f('interval_seconds', 'Expected interval (seconds)', 'number', { min: 30, value: 60 })],
        values => configure(path, values), 'The monitor shows the latest signal and marks it stale after two missed intervals.'), true);
        panel = page.records('System monitoring', data, [['System', 'name'], ['Interval (s)', 'interval_seconds'],
            ['Status', stat], ['Last heartbeat', row => page.stamp(row.last_seen)]],
        actions(add, markupLink('Core API health', '/api/v1/health', true).markup), row => page.action('Rotate token', () =>
            page.ask('Rotate heartbeat token', [], () => configure(path + '/' + row.id + '/rotate', {}))));
    }
    return page.layout(page.tabs(tabs, section) + panel);
}

function recommendationCards(page, suggestions) {
    if (!suggestions.length) return '<p class="suite-muted">No priority action in the visible data.</p>';
    return '<ul class="suite-recommendations">' + suggestions.map(item => '<li><span>' + esc(item.text) + '</span>' +
        page.go('Open', item.route) + '</li>').join('') + '</ul>';
}

async function analytics(page) {
    const data = await page.fetch('/analytics');
    const metrics = '<div class="suite-metrics">' + Object.entries(data.metrics).map(([label, value]) =>
        '<div class="card suite-metric"><span>' + esc(label) + '</span><strong>' + esc(value) + '</strong></div>').join('') + '</div>';
    const forecasts = data.sales_forecast;
    let projection = '';
    if (forecasts) {
        const max = Math.max(1, ...forecasts.history.map(row => row.total_minor));
        const bars = forecasts.history.map(row => '<div class="suite-bar"><span>' + esc(row.month) +
            '</span><progress value="' + Math.max(0, row.total_minor) + '" max="' + max + '" aria-label="' + esc(row.month) +
            ' confirmed sales"></progress><strong>' + esc(numMoney(row.total_minor, forecasts.currency)) + '</strong></div>').join('');
        const estimate = forecasts.forecast_minor == null ? 'Awaiting order history' : money(forecasts.forecast_minor, forecasts.currency);
        projection = page.panel('Sales forecast', '<div class="suite-chart"><div class="suite-projection"><span>' +
            esc(forecasts.next_month) + '</span><strong>' + esc(estimate) +
            '</strong><p>' + esc(forecasts.method) + '</p></div>' + bars + '</div>');
    }
    return page.layout('<p class="suite-asof">Updated ' + esc(page.stamp(data.generated_at)) + ' · Refreshes every 15 seconds</p>' +
        metrics + projection + page.panel('Recommended actions', recommendationCards(page, data.recommendations)),
        page.finance ? '<a class="btn secondary" href="/operations/">Finance overview</a>' : '');
}

const commands = {
    projects: 'planning', tasks: 'planning', inventory: 'inventory', crm: 'leads', 'sales orders': 'sales-orders',
    documents: 'documents', chat: 'communication', meetings: 'communication?tab=meetings', analytics: 'analytics',
    'it support': 'it', payroll: 'people?tab=payroll', 'hr and people': 'people', notifications: 'notices',
};

async function assistant(page) {
    const responseBox = (result) => result ? '<section class="card suite-panel"><div class="suite-answer"><h2>Your answer</h2>' +
        '<p>' + esc(result.answer) + '</p><small>' + esc(result.source) + '</small></div>' +
        recommendationCards(page, result.recommendations) + '</section>' : '';
    const ask = (value = '') => page.ask('Ask the business assistant', [notes('question', 'Question or command', value, true)], async body => {
        const command = body.question.toLowerCase().trim().match(/^open\s+([a-z &-]+)[.!]?$/);
        if (command) {
            const route = commands[command[1]] || '';
            if (!route || !page.ctx.permitted(route.split('?')[0])) throw new Error('That workspace command is unavailable.');
            page.ctx.close();
            page.ctx.navigate(route);
            return;
        }
        const result = await page.change('/assistant', body, 'POST', '', false);
        page.answer = result;
        page.ctx.close();
        await page.refresh();
    }, 'For example, ask “What needs attention?” or say “Open projects”.', 'Ask');

    const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
    const voice = Speech ? page.action('Use voice', () => {
        const capture = new Speech();
        capture.lang = 'en-IN';
        capture.interimResults = false;
        capture.maxAlternatives = 1;
        capture.onresult = event => { if (page.main.isConnected && !page.ctx.dialogOpen()) ask(event.results[0][0].transcript); };
        capture.onerror = () => { if (page.main.isConnected) page.ctx.toast('Voice input is unavailable. Type your question.', true); };
        capture.start();
        page.ctx.toast('Listening for a question…');
    }) : '';
    const prompts = ['What needs attention?', 'Show overdue tasks', 'Show the sales forecast'];
    const starting = '<section class="card suite-panel suite-assistant"><h2>What would you like to know?</h2>' +
        '<div class="flex-buttons">' + prompts.map(prompt => page.action(prompt, () => ask(prompt))).join('') + '</div></section>';
    return page.layout(starting + responseBox(page.answer), actions(page.action('Ask a question', () => ask(), true), voice));
}

async function notices(page) {
    const data = await page.list('/notices');
    return page.layout(page.records('Recent notifications', data, [['Update', 'title'], ['Message', row => clipped(row.message)],
        ['Status', row => statusCell(row.read_at ? 'Read' : 'Unread')], ['Received', row => page.stamp(row.created_at)]],
    data.items.some(row => !row.read_at) ? page.confirm('Mark all read', '/notices/read-all', {}) : '',
    row => row.route ? page.go('Open', row.route) : ''));
}

const workspacePages = { workflows, communication, documents, it, analytics, assistant, notices };
export async function renderWorkspace(page) {
    return workspacePages[page.view]?.(page);
}
