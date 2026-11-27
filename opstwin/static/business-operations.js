import { esc } from './ui.js';
import { choiceRows, currencyField, f, notes, numMoney, pick, rich, statusCell } from './business.js';

const stat = row => statusCell(row.status);
const nullDate = (name, label, value = '') => f(name, label, 'date', { value, required: false, nullable: true });
const nameMap = (rows, name = 'name') => new Map(rows.map(row => [row.id, row[name]]));
const actions = (...values) => values.filter(Boolean).join(' ');

function staffFields(row = {}, members = []) {
    return [
        f('full_name', 'Full name', 'text', { value: row.full_name, max: 120 }),
        f('work_email', 'Work email', 'email', { value: row.work_email }),
        f('job_title', 'Job title', 'text', { value: row.job_title }),
        f('department', 'Department', 'text', { value: row.department }),
        f('starts_on', 'Start date', 'date', { value: row.starts_on }),
        currencyField('base_pay', 'Monthly base pay', row.base_pay_minor == null ? '0' : row.base_pay_minor / 100),
        pick('status', 'Status', ['Active', 'Inactive'], row.status || 'Active'),
        pick('user_id', 'Link to a workspace login', members, row.user_id || '', false),
    ];
}

async function people(page) {
    const tabs = [['employees', 'Employee records'], ['attendance', 'Attendance'], ['payroll', 'Payroll']];
    if (page.hr) tabs.unshift(['candidates', 'Recruitment']);
    const section = page.tab(tabs);
    const scope = '/hr/' + section;
    const data = await page.list(scope);
    let panel;
    if (section === 'candidates') {
        const stages = ['Applied', 'Interview', 'Offered', 'Rejected'];
        panel = page.records('Recruitment pipeline', data, [['Candidate', 'full_name'], ['Email', 'email'], ['Position', 'position'],
            ['Stage', row => statusCell(row.stage)], ['Notes', 'notes']],
        page.editor('Add candidate', 'Add candidate', [f('full_name', 'Full name'), f('email', 'Email', 'email'),
            f('position', 'Position'), notes()], scope), row => row.stage === 'Hired' ? '' : actions(
            page.editor('Update stage', 'Update recruitment stage', [pick('stage', 'Stage', stages, row.stage)],
                scope + '/' + row.id, 'PATCH', '', false),
            row.stage === 'Offered' && page.editor('Hire', 'Hire candidate', async () => [
                f('department', 'Department'), f('starts_on', 'Start date', 'date'), currencyField('base_pay', 'Monthly base pay', '0'),
                pick('user_id', 'Link to a workspace login', await page.members(), '', false),
            ], scope + '/' + row.id + '/hire', 'POST', 'This creates the employee record.', false)));
    } else if (section === 'employees') {
        panel = page.records(page.hr ? 'Employee directory' : 'My employee record', data,
            [['Employee', 'full_name'], ['Job title', 'job_title'], ['Department', 'department'], ['Starts', 'starts_on'],
                ['Monthly base pay', row => numMoney(row.base_pay_minor, row.currency)], ['Status', stat]],
            page.hr ? page.editor('Add employee', 'Add employee', async () => staffFields({}, await page.members()), scope) : '',
            page.hr ? row => page.editor('Edit', 'Edit employee', async () => staffFields(row, await page.members()),
                scope + '/' + row.id, 'PUT', '', false) : null);
    } else if (section === 'attendance') {
        const punch = (label) => page.confirm(label, scope, { action: label });
        const manage = page.hr ? page.action('Record for employee', async () => {
            const employees = choiceRows((await page.options('/hr/employees')).filter(row => row.status === 'Active'), row => row.full_name);
            await page.ask('Employee attendance', [pick('employee_id', 'Employee', employees),
                pick('action', 'Action', ['Check in', 'Check out'])], body => page.change(scope, body));
        }, true) : '';
        panel = page.records('Attendance log', data, [['Employee', 'employee_name'], ['Work date', 'work_date'],
            ['Check in', row => page.stamp(row.started_at)], ['Check out', row => page.stamp(row.ended_at)]],
        actions(punch('Check in'), punch('Check out'), manage));
    } else {
        const creation = page.hr ? page.editor('Create payroll entry', 'Create payroll entry', async () => [
            pick('employee_id', 'Employee', choiceRows((await page.options('/hr/employees'))
                .filter(row => row.status === 'Active'), row => row.full_name)),
            f('period', 'Payroll month', 'month'), currencyField('additions', 'Additions', '0'),
            currencyField('deductions', 'Deductions', '0'),
        ], scope, 'POST', 'Base pay comes from the employee record.') : '';
        panel = page.records('Payroll register', data, [['Employee', 'employee_name'], ['Month', 'period'],
            ['Base pay', row => numMoney(row.base_minor, row.currency)], ['Additions', row => numMoney(row.additions_minor, row.currency)],
            ['Deductions', row => numMoney(row.deductions_minor, row.currency)], ['Net pay', row => numMoney(row.net_minor, row.currency)],
            ['Status', stat], ['Payment ref.', 'reference']], creation, page.hr ? row => {
            const url = scope + '/' + row.id;
            if (row.status === 'Draft') return page.confirm('Approve', url, { status: 'Approved' }, 'PATCH');
            if (row.status === 'Approved') return page.action('Record payment', () => page.ask('Record payroll payment',
                [f('reference', 'Payment reference')], data => page.change(url, { ...data, status: 'Paid' }, 'PATCH')));
            return '';
        } : null);
    }
    return page.layout(page.tabs(tabs, section) + panel);
}

async function planning(page) {
    const root = '/planning';
    if (!page.query.project) {
        const data = await page.list(root);
        return page.layout(page.records('Projects', data, [['Project', 'name'], ['Project manager', 'manager_name'],
            ['Deadline', 'deadline']], page.go('CRM projects', 'projects'),
        row => page.go('Open plan', page.route({ project: row.id, tab: 'tasks' }))));
    }
    const tabs = [['tasks', 'Tasks'], ['milestones', 'Milestones'], ['resources', 'Resources']];
    const section = page.tab(tabs);
    const prefix = root + '/' + encodeURIComponent(page.query.project);
    const scope = prefix + '/' + section;
    const data = await page.list(scope);
    const { manage, project } = data;
    const usernames = nameMap(await page.options('/people-options'));
    let panel;
    if (section === 'tasks') {
        const taskFields = async (row = {}) => [
            f('title', 'Task name', 'text', { value: row.title }), nullDate('due_on', 'Due date', row.due_on),
            pick('assignee_id', 'Assignee', await page.members(), row.assignee_id || '', false),
            pick('milestone_id', 'Milestone', choiceRows(await page.options(prefix + '/milestone-options'), item => item.title),
                row.milestone_id || '', false), notes('notes', 'Details', row.notes || ''),
        ];
        const milestones = nameMap(await page.options(prefix + '/milestone-options'), 'title');
        panel = page.records('Project tasks', data, [['Task', 'title'], ['Milestone', row => milestones.get(row.milestone_id)],
            ['Assignee', row => usernames.get(row.assignee_id)], ['Due', 'due_on'], ['Status', stat], ['Details', 'notes']],
        manage ? page.editor('Add task', 'Add task', () => taskFields(), scope) : '',
        row => actions(
            manage && page.editor('Edit', 'Edit task', () => taskFields(row), scope + '/' + row.id, 'PUT', '', false),
            page.editor('Update status', 'Task status', [pick('status', 'Status', ['Open', 'In progress', 'Completed'], row.status)],
                scope + '/' + row.id, 'PATCH', '', false)));
    } else if (section === 'milestones') {
        const fields = (row = {}) => [f('title', 'Milestone', 'text', { value: row.title }),
            f('due_on', 'Due date', 'date', { value: row.due_on }),
            pick('status', 'Status', ['Open', 'Completed'], row.status || 'Open')];
        panel = page.records('Milestones', data, [['Milestone', 'title'], ['Due date', 'due_on'], ['Status', stat]],
            manage ? page.editor('Add milestone', 'Add milestone', fields(), scope) : '',
            manage ? row => page.editor('Edit', 'Edit milestone', fields(row), scope + '/' + row.id, 'PUT', '', false) : null);
    } else {
        const fields = async (row = {}) => [pick('user_id', 'Team member', await page.members(), row.user_id || ''),
            f('responsibility', 'Responsibility', 'text', { value: row.responsibility }),
            f('planned_hours', 'Planned hours', 'number', { min: 1, value: row.planned_hours })];
        panel = page.records('Resource allocations', data, [['Team member', row => usernames.get(row.user_id)],
            ['Responsibility', 'responsibility'], ['Planned hours', 'planned_hours']],
        manage ? page.editor('Allocate member', 'Allocate a resource', () => fields(), scope, 'PUT') : '',
        manage ? row => actions(
            page.editor('Update', 'Update resource allocation', () => fields(row), scope, 'PUT', '', false),
            page.confirm('Remove allocation', scope + '/' + row.id, undefined, 'DELETE')) : null);
    }
    const navigation = actions(page.go('All plans', 'planning'), manage && page.editor('Set deadline', 'Project deadline',
        [nullDate('deadline', 'Deadline', project.deadline || '')], prefix, 'PATCH', '', false));
    return page.layout('<div class="suite-project"><h2>' + esc(project.name) + '</h2><p>Deadline ' +
        esc(project.deadline || 'not set') + '</p></div>' + page.tabs(tabs, section) + panel, navigation);
}

const inventoryBase = '/inventory/';
const catalog = {
    suppliers: { label: 'Supplier', columns: [['Name', 'name'], ['Email', 'email'], ['Phone', 'phone']],
        fields: row => [f('name', 'Supplier name', 'text', { value: row.name }), f('email', 'Email', 'email',
            { value: row.email, required: false }), f('phone', 'Phone', 'tel', { value: row.phone, required: false })] },
    warehouses: { label: 'Warehouse', columns: [['Name', 'name'], ['Location', 'location']],
        fields: row => [f('name', 'Warehouse name', 'text', { value: row.name }), f('location', 'Location', 'text', { value: row.location })] },
    items: { label: 'Item', columns: [['SKU', 'sku'], ['Name', 'name'], ['Unit', 'unit'], ['Reorder level', 'reorder_level']],
        fields: row => [f('sku', 'SKU', 'text', { value: row.sku }), f('name', 'Item name', 'text', { value: row.name }),
            f('unit', 'Unit of measure', 'text', { value: row.unit || 'pcs' }),
            f('reorder_level', 'Reorder level', 'number', { value: row.reorder_level ?? 0, min: 0 })] },
};
async function inventory(page) {
    const tabs = [['stock', 'Stock'], ['purchases', 'Purchase orders'], ['movements', 'Movement log'], ['items', 'Items'],
        ['suppliers', 'Suppliers'], ['warehouses', 'Warehouses']];
    const section = page.tab(tabs);
    const scope = inventoryBase + section;
    const data = await page.list(scope);
    const products = async () => choiceRows(await page.options(inventoryBase + 'items'), row => row.sku + ' · ' + row.name);
    const warehouses = async () => choiceRows(await page.options(inventoryBase + 'warehouses'), row => row.name);
    let panel;
    if (section in catalog) {
        const meta = catalog[section];
        panel = page.records(tabs.find(([key]) => key === section)[1], data, meta.columns,
            page.editor('Add ' + meta.label.toLowerCase(), 'Add ' + meta.label.toLowerCase(), meta.fields({}), scope),
            row => page.editor('Edit', 'Edit ' + meta.label.toLowerCase(), meta.fields(row), scope + '/' + row.id, 'PUT', '', false));
    } else if (section === 'stock' || section === 'movements') {
        const move = page.editor('Post stock movement', 'Post stock movement', async () => [
            pick('action', 'Movement', ['Receive stock', 'Issue stock', 'Transfer']),
            pick('item_id', 'Stock item', await products()), pick('warehouse_id', 'Source or receiving warehouse', await warehouses()),
            pick('destination_id', 'Destination for transfers', await warehouses(), '', false),
            f('units', 'Units', 'number', { min: 1 }), f('reason', 'Reason'),
        ], inventoryBase + 'movements', 'POST', 'A transfer posts an issue and a receipt together.');
        if (section === 'stock') {
            panel = page.records('Stock balances', data, [['SKU', 'sku'], ['Item', 'item_name'], ['Warehouse', 'warehouse_name'],
                ['Balance', row => row.balance + ' ' + row.unit], ['Reorder level', 'reorder_level'],
                ['Availability', row => statusCell(row.balance < row.reorder_level ? 'Low stock' : 'In stock')]], move);
        } else {
            const items = new Map(await products());
            const sites = new Map(await warehouses());
            panel = page.records('Stock movement log', data, [['Item', row => items.get(row.item_id)],
                ['Warehouse', row => sites.get(row.warehouse_id)], ['Change', 'units'], ['Reason', 'reason'],
                ['Recorded', row => page.stamp(row.created_at)]], move);
        }
    } else {
        const [items, sites, suppliers] = await Promise.all([products(), warehouses(), page.options(inventoryBase + 'suppliers')]);
        const productNames = new Map(items), sitesById = new Map(sites), supplierNames = nameMap(suppliers);
        const create = page.editor('Create purchase', 'Create purchase order', [
            pick('supplier_id', 'Supplier', choiceRows(suppliers, row => row.name)), pick('item_id', 'Stock item', items),
            pick('warehouse_id', 'Receiving warehouse', sites), f('units', 'Units', 'number', { min: 1 }),
            currencyField('unit_cost', 'Unit cost'), notes(),
        ], scope);
        panel = page.records('Purchase orders', data, [['Supplier', row => supplierNames.get(row.supplier_id)],
            ['Item', row => productNames.get(row.item_id)], ['Warehouse', row => sitesById.get(row.warehouse_id)],
            ['Units', 'units'], ['Total', row => numMoney(row.units * row.unit_cost_minor, row.currency)],
            ['Status', stat], ['Created', row => page.stamp(row.created_at)]], create, row => {
            const path = scope + '/' + row.id + '/transition';
            const steps = row.status === 'Draft' ? ['Submit'] : row.status === 'Approved' ? ['Receive'] :
                row.status === 'Submitted' && (page.admin || row.reviewer_id === page.actor) ? ['Approve', 'Reject'] : [];
            return steps.map(action => page.confirm(action, path, { action })).join(' ');
        });
    }
    return page.layout(page.tabs(tabs, section) + panel);
}

async function sales(page) {
    const path = '/sales/orders';
    const data = await page.list(path);
    const initialLead = page.query.lead || '';
    const create = page.editor('Create sales order', 'Create sales order', async () => {
        const records = await page.options('/sales/order-leads');
        return [pick('lead_id', 'Won lead', choiceRows(records, row => row.title + ' · ' + row.customer_name), initialLead),
            f('order_number', 'Order number'), notes()];
    }, path, 'POST', 'The order starts with the customer and value recorded on the lead.');
    const navigation = actions(page.go('CRM pipeline', 'leads'),
        page.finance && '<a class="btn secondary" href="/operations/?tab=quotes">Quotations</a>');
    return page.layout(page.records('Sales order register', data, [['Order', 'order_number'], ['Customer', 'customer_name'],
        ['Lead', row => rich(page.go(row.lead_title, 'leads/' + row.lead_id))],
        ['Value', row => numMoney(row.total_minor, row.currency)], ['Status', stat], ['Created', row => page.stamp(row.created_at)]],
    create, row => {
        const next = row.status === 'Draft' ? ['Confirmed', 'Cancelled'] : row.status === 'Confirmed' ? ['Fulfilled', 'Cancelled'] : [];
        const labels = { Confirmed: 'Confirm', Cancelled: 'Cancel order', Fulfilled: 'Fulfil' };
        return next.map(status => page.confirm(labels[status], path + '/' + row.id, { status }, 'PATCH')).join(' ');
    }), navigation);
}

const operationPages = { people, planning, inventory, 'sales-orders': sales };
export async function renderOperations(page) {
    return operationPages[page.view]?.(page);
}
