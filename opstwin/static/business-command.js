import { startRuntime } from './business-strategy.js';
import { f, notes, pick, statusCell } from './business.js';
import { esc, empty, info, table } from './ui.js';

const root = '/command';
const admins = ['owner', 'admin'];
const managers = [...admins, 'sales_manager', 'project_manager', 'finance_user', 'department_manager',
    'hr_manager', 'inventory_manager', 'it_manager'];
const value = (n, unit = 'count') => n == null ? 'Unavailable' : unit === 'count' ? String(n) :
    new Intl.NumberFormat(undefined, { style: 'currency', currency: unit }).format(n / 100);

async function proposal(page, title = '', exceptionId = null, brief = '') {
    const requestId = crypto.randomUUID();
    const members = await page.members();
    await page.ask('Propose management action', [
        f('title', 'Action title', 'text', { value: title, max: 120 }),
        notes('brief', 'Decision brief', brief),
        pick('assignee_id', 'Assign to', members),
        f('due_on', 'Due date', 'date'),
        pick('priority', 'Priority', ['Normal', 'High', 'Urgent'], 'Normal'),
    ], form => page.change(root + '/actions', { ...form, request_id: requestId, exception_id: exceptionId }),
    'An independent owner or admin must approve this action before assignment.', 'Submit for approval');
}

function actionView(page, result, manager, selected) {
    const open = selected ? page.panel(selected.title, info([
        ['Decision brief', selected.brief], ['Reviewer reason', selected.decision], ['Outcome', selected.outcome],
    ])) : '';
    const actions = row => {
        const base = root + '/actions/' + row.id;
        const inspect = page.go('Inspect', page.route({ tab: 'actions', action: row.id, at: page.offset }));
        const review = row.status === 'Proposed' && admins.includes(page.role) && page.actor !== row.created_by ?
            page.action('Review', () => page.ask('Review management action', [
                pick('decision', 'Decision', ['Approve', 'Reject']), f('reason', 'Reason', 'text', { max: 120 }),
            ], data => page.change(base + '/review', data), row.title + ' · ' + row.assignee + ' · due ' + row.due_on +
                (row.brief ? ' · ' + row.brief : ''), 'Record decision')) : '';
        const finish = row.status === 'Assigned' && (row.assignee_id === page.actor || admins.includes(page.role)) ?
            page.editor('Close action', 'Close management action', [notes('outcome', 'Outcome', '', true)], base + '/complete') : '';
        const remind = row.status === 'Assigned' && (row.created_by === page.actor || admins.includes(page.role)) ?
            page.confirm('Remind assignee', base + '/remind', {}) + (manager ? startRuntime(page, { actionId: row.id }) : '') : '';
        return inspect + review + finish + remind;
    };
    return open + page.records('Management actions', result, [
        ['Action', 'title'], ['Assignee', 'assignee'], ['Priority', 'priority'], ['Due', 'due_on'],
        ['State', row => statusCell(row.status) ], ['Created', row => page.stamp(row.created_at)],
    ], manager ? page.action('Propose action', () => proposal(page), true) : '', actions);
}

async function ask(page) {
    await page.ask('Ask the Command Centre', [notes('question', 'Question or proposed action', '', true)], async form => {
        const response = await page.change(root + '/ask', form, 'POST', '', false);
        if (response.suggested_title) return proposal(page, response.suggested_title);
        const sources = response.sources.map(metric => '<li>' + esc(metric.source) + ' · ' +
            esc(metric.as_of ? page.stamp(metric.as_of) : 'Unavailable') + ' ' + page.go('Open source', metric.route) + '</li>').join('');
        page.ctx.open('Command Centre answer', '', '<p class="command-answer">' + esc(response.answer) + '</p>' +
            (sources ? '<ul class="command-sources">' + sources + '</ul>' : '') + page.ctx.footer('Close'),
        () => page.ctx.close());
    }, 'Try “Where are the bottlenecks?” or “Draft an action to review overdue tasks”.', 'Ask');
}

function dashboardView(page, report) {
    const metrics = new Map(report.metrics.map(row => [row.key, row]));
    const controls = [
        page.action('Ask a question', () => ask(page)),
        page.go('Agent orchestration', 'runtime'),
        page.confirm('Collect snapshot', root + '/collect', {}, 'POST', 'Save the latest KPI readings and reconcile the exception queue.'),
        admins.includes(page.role) ? page.action('Set KPI target', () => page.ask('Set KPI target', [
            pick('metric', 'KPI', report.metrics.filter(row => row.key !== 'assigned_overdue_tasks').map(row =>
                [row.key, row.name + (row.unit === 'count' ? ' · count' : ' · ' + row.unit)])),
            f('goal', 'Target value', 'number', { min: 0, step: '.01' }),
            f('tolerance', 'Tolerance in the same unit', 'number', { value: 0, min: 0, step: '.01' }),
        ], form => page.change(root + '/target', form, 'PUT'), 'Staffing uses a minimum target. Other KPIs use a maximum.')) : '',
    ].join('');

    const kpis = page.panel('KPI scorecard', table(['KPI', 'Actual', 'Target', 'Variance', 'State', 'Source sampled'], report.metrics.map(row => [
        esc(row.name), esc(value(row.actual, row.unit)), esc(row.target == null ? '—' :
            (row.direction === 'at_most' ? '≤ ' : '≥ ') + value(row.target, row.unit)),
        esc(row.variance == null ? '—' : value(row.variance, row.unit)), statusCell(row.status).markup,
        esc(row.as_of ? page.stamp(row.as_of) : 'Unavailable') + ' ' + page.go(row.source, row.route),
    ])), controls);
    const exceptions = page.panel('Exception queue', table(['KPI', 'Last confirmed value', 'Target', 'Opened', 'Action'],
        report.exceptions.map(row => {
            const metric = metrics.get(row.metric);
            return [esc(metric?.name || row.metric), esc(value(row.actual, row.unit)), esc(value(row.goal, row.unit)),
                esc(page.stamp(row.opened_at)), page.action('Propose response', () => proposal(page,
                    'Review ' + (metric?.name || row.metric).toLowerCase(), row.id,
                    'Check the source records, confirm the cause and recommend a corrective action.'))];
        }), 'No open exceptions recorded'));
    const candidates = report.metrics.filter(row => row.status === 'Exception');
    const bottlenecks = page.panel('Decision brief', candidates.length ? '<ul class="command-sources">' + candidates.map(row =>
        '<li>' + esc(row.name + ' · actual ' + value(row.actual, row.unit) + ' · target ' + value(row.target, row.unit)) +
        ' <span>Review source records, confirm the cause, then assign a corrective action or review the target.</span></li>').join('') + '</ul>' :
        empty('No out-of-tolerance readings', 'Unavailable readings and KPIs without targets are shown above.'));
    const { score } = report;
    const scorecard = page.panel('Execution measures', table(['Measure', 'Value'], [
        ['KPI coverage', score.kpi_coverage_percent, '%'],
        ['Decision-to-assignment time', score.decision_to_action_minutes, ' min'],
        ['Exception resolution time', score.exception_resolution_minutes, ' min'],
        ['Action closure', score.closure_percent, '%'],
        ['Sales forecast backtest error', score.forecast_backtest_error_percent, '%'],
        ['Overdue management actions', report.overdue_actions, ''],
    ].map(([label, amount, unit]) => [esc(label), esc(amount == null ? 'Insufficient data' : amount + unit)])));
    const collisions = page.panel('Conflicting priorities', table(['Assignee', 'Due date', 'Open high or urgent actions'],
        report.conflicts.map(row => [esc(row.assignee), esc(row.due_on), esc(row.actions.join(' · '))]), 'No same-day high-priority collisions'));
    const pack = page.panel('Management meeting pack', '<div class="suite-panel-body"><p>' +
        esc('Prepared ' + page.stamp(report.as_of) + ' · ' + report.sample_count + ' recorded snapshots') + '</p></div>' +
        table(['KPI', 'Change from earliest saved reading', 'Baseline', 'Source'], report.changes.map(row => [
            esc(row.name), esc(value(row.change, row.unit)), esc(page.stamp(row.baseline_at)), page.go(row.source, row.route),
        ]), 'Collect a snapshot to start measuring change'),
        page.action('Print meeting pack', () => window.print()));
    return kpis + bottlenecks + exceptions + pack + scorecard + collisions;
}

export async function renderCommand(page) {
    const manager = managers.includes(page.role);
    const tabs = [['day', 'Daily view'], ['week', 'Weekly view'], ['actions', 'Actions']];
    const active = manager ? page.tab(tabs) : 'actions';
    let body;
    if (active === 'actions') {
        const key = page.query.action;
        const [result, selected] = await Promise.all([
            page.list(root + '/actions'),
            /^[\da-f-]{36}$/i.test(key ?? '') ? page.fetch(root + '/actions/' + key) : null,
        ]);
        body = actionView(page, result, manager, selected);
    } else {
        body = dashboardView(page, await page.fetch(root + '/dashboard', { days: active === 'day' ? 1 : 7 }));
    }
    return page.layout((manager ? page.tabs(tabs, active, { action: undefined }) : '') + body);
}
