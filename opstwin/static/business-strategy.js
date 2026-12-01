import { choiceRows, currencyField, f, notes, pick, rich, statusCell } from './business.js';
import { esc, money, table } from './ui.js';

const strategyRoot = '/strategy';
const runtimeRoot = '/runtime';
const closed = new Set(['Completed', 'Failed', 'Stopped', 'Rejected', 'Expired', 'Budget exceeded']);
const leaders = new Set(['owner', 'admin', 'sales_manager', 'department_manager', 'project_manager', 'finance_user']);
const categories = ['Strength', 'Weakness', 'Opportunity', 'Threat', 'Political', 'Economic', 'Social',
    'Technological', 'Legal', 'Environmental', 'Competitor', 'Internal'];
const ratio = value => value == null ? '—' : value + '%';
const amount = (value, currency) => value == null ? '—' : money(value, currency);
const stats = rows => '<dl class="overview-figures">' + rows.map(([name, value]) =>
    '<div><dt>' + esc(name) + '</dt><dd>' + esc(value ?? '—') + '</dd></div>').join('') + '</dl>';
const optionalMoney = (name, label) => ({ ...currencyField(name, label), required: false, nullable: true });
const reading = (name, label) => f(name, label, 'number', { step: '0.0001' });

export function startRuntime(page, { initiativeId = null, actionId = null } = {}) {
    const path = runtimeRoot + '/runs';
    const requestId = crypto.randomUUID();
    const defaultRequest = actionId ? 'Remind management action assignee' : initiativeId ? 'Activate strategic initiative' : 'Collect KPI snapshot';
    return page.action(actionId ? 'Run reminder workflow' : initiativeId ? 'Start activation' : 'New workflow run', () => page.ask('Start workflow run', [
        f('request', 'Workflow request', 'text', { value: defaultRequest, max: 120 }),
        f('step_limit', 'Maximum step attempts', 'number', { min: 1, max: 6, value: 4 }),
        f('timeout_minutes', 'Deadline in minutes', 'number', { min: 1, max: 1440, value: 60 }),
    ], async values => {
        const run = await page.change(path, { ...values, request_id: requestId, initiative_id: initiativeId, action_id: actionId }, 'POST', '', false);
        page.ctx.navigate('runtime?run=' + encodeURIComponent(run.id));
    }, initiativeId ? 'An independent owner or admin must approve this activation.' :
        actionId ? 'Uses the Command Centre reminder cooldown and verifies the saved notification.' :
        'Try “Collect KPI snapshot” or “Refresh Command Centre”. Open the source record to run other workflows.', 'Create run'), true);
}

async function runDetail(page) {
    const path = runtimeRoot + '/runs/' + encodeURIComponent(page.query.run);
    const run = await page.fetch(path);
    let actions = page.go('All runs', 'runtime') + page.action('Refresh run', () => page.refresh());
    if (!closed.has(run.status)) {
        if (page.admin || page.actor === run.requester_id) actions += page.confirm(run.expired ? 'Close expired run' : 'Stop run', path + '/stop', {});
        if (!run.expired) actions += page.confirm(run.paused ? 'Resume run' : 'Pause run', path + '/pause', { paused: !run.paused }, 'PUT');
        if (!run.expired && !run.paused && run.enabled && page.actor === run.requester_id && ['Ready', 'Blocked'].includes(run.status)) {
            actions += page.action(run.status === 'Blocked' ? 'Retry step' : 'Advance step',
                () => page.change(path + '/advance', { expected_steps: run.steps_used }, 'POST', 'Run updated.'), true);
        }
        if (!run.expired && run.status === 'Awaiting approval' && page.admin && run.requester_id !== page.actor) {
            actions += page.editor('Review run', 'Review run', [pick('decision', 'Decision', ['Approve', 'Reject']),
                f('reason', 'Reason', 'text', { max: 120 })], path + '/review');
        }
    }
    if (run.result?.action_id) actions += page.go('Open management action', run.result.route);
    if (run.result?.objective_id) actions += page.go('Open objective', 'strategy?objective=' + encodeURIComponent(run.result.objective_id) + '&tab=initiatives');
    const summary = page.panel(run.label, stats([
        ['Status', run.expired ? 'Deadline passed' : !closed.has(run.status) && run.paused ? 'Paused · ' + run.status : run.status], ['Workspace runtime', run.enabled ? 'Enabled' : 'Paused'],
        ['Request', run.request], ['Step attempts', run.steps_used + ' / ' + run.step_limit], ['Retries', run.retries],
        ['Deadline', page.stamp(run.deadline)], ['Approval reason', run.decision],
    ]));
    const plan = page.panel('Execution plan', table(['Step', 'Agent', 'State'], run.plan.map(([step, agent], index) =>
        [esc(step), esc(agent), esc(index < run.cursor ? 'Verified' : index === run.cursor && !closed.has(run.status) ? 'Next' : 'Pending')])));
    const trace = page.panel('Execution trace', table(['Step', 'Agent', 'Outcome', 'Detail', 'Time'],
        run.trace.map(event => [esc(event.step), esc(event.agent), esc(event.outcome), esc(event.detail), esc(page.stamp(event.created_at))])));
    const results = run.result?.metrics ? page.panel('KPI snapshot', table(['Metric', 'Actual', 'Status', 'Source', 'As of'],
        run.result.metrics.map(row => [esc(row.name), esc(row.actual == null ? '—' : row.unit === 'count' ? row.actual : amount(row.actual, row.unit)),
            esc(row.status), esc(row.source), esc(page.stamp(row.as_of))])), page.go('Command Centre', 'command')) : '';
    return page.layout(summary + plan + results + trace, actions);
}

export async function renderRuntime(page) {
    if (page.query.run) return runDetail(page);
    const data = await page.fetch(runtimeRoot, { offset: page.offset });
    const metrics = data.metrics;
    const header = page.panel('Runtime health', stats([
        ['Execution', data.enabled ? 'Enabled' : 'Paused'], ['Completion rate', ratio(metrics.completion_percent)],
        ['Retry rate', ratio(metrics.retry_percent)], ['Policy denials', metrics.policy_denials],
        ['Attempts per completed run', metrics.steps_per_completed_run],
        ['Recent average completion', metrics.average_recent_completion_seconds == null ? '—' : metrics.average_recent_completion_seconds + ' sec'],
    ]));
    const catalogue = page.panel('Workflow catalogue', table(['Workflow', 'Sample request', 'Approval'], Object.values(data.catalogue)
        .map(row => [esc(row.label), esc(row.requests[0]), row.approval ? 'Independent owner or admin' : 'Role access'])));
    const runs = page.records('Workflow runs', data.runs, [
        ['Workflow', row => data.catalogue[row.workflow]?.label ?? row.workflow], ['Status', row => statusCell(!closed.has(row.status) && row.paused ? 'Paused' : row.status)],
        ['Attempts', 'steps_used'], ['Created', row => page.stamp(row.created_at)], ['Deadline', row => page.stamp(row.deadline)],
    ], '', row => page.go('Open run', 'runtime?run=' + encodeURIComponent(row.id)));
    const policy = page.admin ? page.confirm(data.enabled ? 'Pause runtime' : 'Enable runtime', runtimeRoot + '/policy',
        { enabled: !data.enabled }, 'PUT', 'Changes apply to all runs within this workspace.') : '';
    return page.layout(header + catalogue + runs, policy + (data.enabled ? startRuntime(page) : ''));
}

function newObjective(page, parentId = null) {
    const requestPath = strategyRoot + '/objectives';
    return page.action(parentId ? 'Add child objective' : 'New objective', async () => {
        const owners = await page.members(row => leaders.has(row.role));
        await page.ask('New strategic objective', [
            f('title', 'Objective', 'text', { max: 120 }), notes('rationale', 'Rationale and commercial context', '', true),
            pick('owner_id', 'Objective owner', owners), f('due_on', 'Target date', 'date'),
        ], async values => {
            const result = await page.change(requestPath, { ...values, parent_id: parentId }, 'POST', '', false);
            page.ctx.navigate('strategy?objective=' + encodeURIComponent(result.id));
        });
    }, true);
}

function evidenceView(page, item, path) {
    const add = page.editor('Record evidence', 'Record evidence', [
        pick('category', 'Category', categories), f('subject', 'Subject or competitor', 'text', { max: 120 }),
        notes('finding', 'Finding or assumption', '', true), f('source', 'Source reference', 'text', { max: 120 }),
        f('reference', 'Source URL', 'url', { required: false, nullable: true }),
        pick('quality', 'Evidence quality', ['Verified', 'Preliminary', 'Assumption']), f('observed_on', 'Observation date', 'date'),
    ], path + '/evidence');
    return page.panel('SWOT, PESTLE and competitor evidence', table(['Category', 'Subject', 'Finding', 'Source', 'Quality', 'Observed'],
        item.evidence.map(row => [esc(row.category), esc(row.subject), esc(row.finding),
            row.reference ? '<a class="suite-textlink" rel="noopener noreferrer" target="_blank" href="' + esc(row.reference) + '">' +
                esc(row.source) + '</a>' : esc(row.source), esc(row.quality), esc(row.observed_on)])), add);
}

function scenarioView(page, item, path) {
    const options = item.status === 'Draft' ? page.editor('Model scenario', 'Model scenario', [
        f('title', 'Scenario', 'text', { max: 120 }), notes('assumptions', 'Assumptions, time horizon and risks', '', true),
        currencyField('investment', 'Estimated investment · ' + page.currency),
        currencyField('expected_benefit', 'Estimated benefit · ' + page.currency),
        f('people_days', 'Staff days needed', 'number', { min: 0, max: 1000000 }),
    ], path + '/scenarios') : '';
    return page.panel('Scenario comparison', table(['Scenario', 'Assumptions', 'Est. investment', 'Est. benefit', 'Est. net benefit',
        'Staff days', 'Est. ROI'], item.scenarios.map(row => [
        esc(row.title + (item.selected_scenario_id === row.id ? ' · Selected' : '')), esc(row.assumptions),
        esc(amount(row.investment, row.currency)), esc(amount(row.expected_benefit, row.currency)),
        esc(amount(row.net_benefit, row.currency)), esc(row.people_days), esc(ratio(row.expected_roi_percent)),
    ])), options);
}

function resultsView(page, item, path) {
    const add = item.status === 'Rejected' ? '' : page.editor('Add key result', 'Add key result', [
        f('title', 'Key result', 'text', { max: 120 }), f('unit', 'Measurement unit', 'text', { max: 120 }),
        reading('baseline', 'Baseline'), reading('target', 'Target'),
    ], path + '/results');
    return page.panel('Key results and drift', table(['Key result', 'Baseline', 'Target', 'Actual', 'Source', 'Progress', 'Drift', 'Actions'],
        item.results.map(row => {
            const observe = item.status === 'Approved' && (page.admin || item.owner_id === page.actor) ?
                page.editor('Record actual', 'Record actual', [
                    reading('actual', 'Actual value'), f('source', 'Measurement source', 'text', { max: 120 }),
                    f('observed_on', 'Measurement date', 'date'),
                ], strategyRoot + '/results/' + encodeURIComponent(row.id) + '/observation', 'POST', '', false) : '';
            return [esc(row.title + ' · ' + row.unit), esc(row.baseline), esc(row.target), esc(row.actual ?? '—'),
                esc(row.source ? row.source + ' · ' + row.observed_on : '—'), esc(ratio(row.progress_percent)), esc(row.drift), observe];
        })), add);
}

function initiativeView(page, item, path) {
    const add = item.status === 'Approved' ? page.editor('Propose initiative', 'Propose initiative', async () => [
        f('title', 'Initiative', 'text', { max: 120 }), pick('owner_id', 'Initiative owner', await page.members(row => leaders.has(row.role))),
        f('due_on', 'Due date', 'date'),
    ], path + '/initiatives') : '';
    return page.panel('Initiative roadmap', table(['Initiative', 'Owner', 'Due', 'State', 'Outcome', 'Actual ROI', 'Benefit variance', 'Actions'],
        item.initiatives.map(row => {
            let actions = row.execution_run && page.admin ? page.go('Execution trace', 'runtime?run=' + encodeURIComponent(row.execution_run)) : '';
            if (row.status === 'Proposed') actions += startRuntime(page, { initiativeId: row.id });
            if (row.status === 'Active' && (page.admin || row.owner_id === page.actor)) {
                actions += page.editor('Record outcome', 'Record outcome', [
                    notes('outcome', 'Outcome and next steps', '', true),
                    optionalMoney('actual_cost', 'Actual cost · ' + row.currency),
                    optionalMoney('actual_benefit', 'Actual benefit · ' + row.currency),
                    f('source', 'Financial source reference', 'text', { max: 120, required: false, nullable: true }),
                ], strategyRoot + '/initiatives/' + encodeURIComponent(row.id) + '/outcome');
            }
            return [esc(row.title), esc(row.owner), esc(row.due_on), esc(row.overdue ? 'Overdue' : row.status),
                esc(row.actual_source ? row.outcome + ' · ' + row.actual_source : row.outcome ?? '—'), esc(ratio(row.roi_percent)),
                esc(amount(row.benefit_variance, row.currency)), actions];
        })), add);
}

function reviewView(page, item) {
    const scenario = item.scenarios.find(row => item.selected_scenario_id === row.id);
    const evidence = (quality) => item.evidence.filter(row => row.quality === quality).length;
    const review = page.panel('Leadership review', stats([
        ['Approved scenario', scenario?.title], ['Evidence marked verified', evidence('Verified')],
        ['Preliminary evidence', evidence('Preliminary')], ['Recorded assumptions', evidence('Assumption')],
        ['Benefit forecast variance', amount(item.metrics.benefit_forecast_variance, item.metrics.forecast_currency)],
    ]) + (scenario ? '<p class="command-answer">' + esc(scenario.assumptions) + '</p>' : ''));
    const priorities = page.panel('Items to reprioritise', table(['Item', 'Suggested review'], item.review_priorities.map(row =>
        [esc(row.title), esc(row.action)]), 'No drift or overdue work to review'));
    const children = page.panel('Child objectives', table(['Objective', 'Status', 'Target date'], item.children.map(row =>
        [page.go(row.title, 'strategy?objective=' + encodeURIComponent(row.id)), esc(row.status), esc(row.due_on)]), 'No child objectives yet'));
    return review + priorities + children;
}

async function strategyDetail(page) {
    const path = strategyRoot + '/objectives/' + encodeURIComponent(page.query.objective);
    const item = await page.fetch(path);
    const tabs = [['results', 'Key results'], ['evidence', 'Evidence'], ['scenarios', 'Scenarios'], ['initiatives', 'Initiatives'], ['review', 'Review pack']];
    const current = page.tab(tabs);
    let actions = page.go('All objectives', 'strategy');
    if (item.parent_id) actions += page.go('Parent objective', 'strategy?objective=' + encodeURIComponent(item.parent_id));
    if (item.status === 'Approved') actions += newObjective(page, item.id);
    if (page.admin && item.status === 'Draft') {
        actions += page.editor('Decide objective', 'Leadership decision', [
            pick('decision', 'Decision', ['Approve', 'Reject']),
            pick('scenario_id', 'Selected scenario (approval only)', choiceRows(item.scenarios, row => row.title), '', false),
            notes('reason', 'Decision rationale', '', true),
        ], path + '/decision');
    }
    const snapshot = page.panel(item.title, '<p class="command-answer">' + esc(item.rationale) + '</p>' + stats([
        ['Status', item.status], ['Target date', item.due_on], ['Decision', item.decision],
        ['Measured key results', item.metrics.measured_results + ' / ' + item.results.length],
        ['Average measured OKR progress', ratio(item.metrics.average_okr_progress)], ['Initiative activation', ratio(item.metrics.activation_percent)],
        ['Overdue initiatives', item.metrics.overdue_initiatives],
    ]));
    const views = { results: resultsView, evidence: evidenceView, scenarios: scenarioView, initiatives: initiativeView, review: reviewView };
    return page.layout(snapshot + page.tabs(tabs, current) + views[current](page, item, path), actions);
}

export async function renderStrategy(page) {
    if (page.query.objective) return strategyDetail(page);
    const items = await page.list(strategyRoot + '/objectives');
    return page.layout(page.records('Objective portfolio', items, [
        ['Objective', row => rich(page.go(row.title, 'strategy?objective=' + encodeURIComponent(row.id)))],
        ['Owner', 'owner'], ['Due', 'due_on'], ['Status', row => statusCell(row.status)],
    ]), newObjective(page));
}
