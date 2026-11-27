INSERT INTO roles (id, name) VALUES
    ('hr_manager', 'HR Manager'), ('inventory_manager', 'Inventory Manager'), ('it_manager', 'IT Manager');

CREATE TABLE hr_employees (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL REFERENCES organizations(id),
    full_name TEXT NOT NULL,
    work_email TEXT NOT NULL,
    job_title TEXT NOT NULL,
    department TEXT NOT NULL,
    starts_on TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('Active', 'Inactive')),
    base_pay_minor BIGINT NOT NULL CHECK (base_pay_minor >= 0),
    currency TEXT NOT NULL,
    user_id TEXT,
    UNIQUE (organization_id, id),
    UNIQUE (organization_id, work_email),
    UNIQUE (organization_id, user_id),
    FOREIGN KEY (organization_id, user_id) REFERENCES memberships(organization_id, user_id)
);
CREATE TABLE hr_candidates (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    full_name TEXT NOT NULL, email TEXT NOT NULL, position TEXT NOT NULL, notes TEXT NOT NULL,
    stage TEXT NOT NULL CHECK (stage IN ('Applied', 'Interview', 'Offered', 'Hired', 'Rejected')),
    created_at TEXT NOT NULL, employee_id TEXT,
    FOREIGN KEY (organization_id, employee_id) REFERENCES hr_employees(organization_id, id)
);
CREATE INDEX hr_candidates_org ON hr_candidates(organization_id, created_at);
CREATE TABLE hr_attendance (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    employee_id TEXT NOT NULL, work_date TEXT NOT NULL, started_at TEXT NOT NULL, ended_at TEXT,
    UNIQUE (organization_id, employee_id, work_date),
    FOREIGN KEY (organization_id, employee_id) REFERENCES hr_employees(organization_id, id)
);
CREATE TABLE hr_payroll (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    employee_id TEXT NOT NULL, period TEXT NOT NULL, currency TEXT NOT NULL,
    base_minor BIGINT NOT NULL, additions_minor BIGINT NOT NULL, deductions_minor BIGINT NOT NULL,
    net_minor BIGINT NOT NULL CHECK (net_minor >= 0),
    status TEXT NOT NULL CHECK (status IN ('Draft', 'Approved', 'Paid')),
    reference TEXT NOT NULL, created_at TEXT NOT NULL,
    UNIQUE (organization_id, employee_id, period),
    FOREIGN KEY (organization_id, employee_id) REFERENCES hr_employees(organization_id, id)
);

CREATE UNIQUE INDEX project_workspace_key ON projects (organization_id, id);
ALTER TABLE projects ADD COLUMN deadline TEXT;
CREATE TABLE project_milestones (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    project_id TEXT NOT NULL, title TEXT NOT NULL, due_on TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('Open', 'Completed')),
    UNIQUE (organization_id, project_id, id),
    FOREIGN KEY (organization_id, project_id) REFERENCES projects(organization_id, id)
);
CREATE TABLE project_tasks (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    project_id TEXT NOT NULL, title TEXT NOT NULL, notes TEXT NOT NULL, due_on TEXT,
    status TEXT NOT NULL CHECK (status IN ('Open', 'In progress', 'Completed')),
    milestone_id TEXT, assignee_id TEXT, created_at TEXT NOT NULL,
    FOREIGN KEY (organization_id, project_id) REFERENCES projects(organization_id, id),
    FOREIGN KEY (organization_id, project_id, milestone_id) REFERENCES project_milestones(organization_id, project_id, id),
    FOREIGN KEY (organization_id, assignee_id) REFERENCES memberships(organization_id, user_id)
);
CREATE INDEX project_tasks_org_assignee ON project_tasks (organization_id, assignee_id, status, due_on);
CREATE TABLE project_resources (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    project_id TEXT NOT NULL, user_id TEXT NOT NULL, responsibility TEXT NOT NULL,
    planned_hours INTEGER NOT NULL CHECK (planned_hours > 0),
    UNIQUE (organization_id, project_id, user_id),
    FOREIGN KEY (organization_id, project_id) REFERENCES projects(organization_id, id),
    FOREIGN KEY (organization_id, user_id) REFERENCES memberships(organization_id, user_id)
);

CREATE TABLE inv_suppliers (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    name TEXT NOT NULL, email TEXT NOT NULL, phone TEXT NOT NULL,
    UNIQUE (organization_id, id), UNIQUE (organization_id, name)
);
CREATE TABLE inv_warehouses (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    name TEXT NOT NULL, location TEXT NOT NULL,
    UNIQUE (organization_id, id), UNIQUE (organization_id, name)
);
CREATE TABLE inv_items (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    sku TEXT NOT NULL, name TEXT NOT NULL, unit TEXT NOT NULL, reorder_level INTEGER NOT NULL,
    UNIQUE (organization_id, id), UNIQUE (organization_id, sku)
);
CREATE TABLE inv_purchases (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    supplier_id TEXT NOT NULL, warehouse_id TEXT NOT NULL, item_id TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units > 0), unit_cost_minor BIGINT NOT NULL, currency TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('Draft', 'Submitted', 'Approved', 'Received', 'Rejected')),
    requester_id TEXT NOT NULL, reviewer_id TEXT, notes TEXT NOT NULL, created_at TEXT NOT NULL,
    UNIQUE (organization_id, id),
    FOREIGN KEY (organization_id, supplier_id) REFERENCES inv_suppliers(organization_id, id),
    FOREIGN KEY (organization_id, warehouse_id) REFERENCES inv_warehouses(organization_id, id),
    FOREIGN KEY (organization_id, item_id) REFERENCES inv_items(organization_id, id),
    FOREIGN KEY (organization_id, requester_id) REFERENCES memberships(organization_id, user_id),
    FOREIGN KEY (organization_id, reviewer_id) REFERENCES memberships(organization_id, user_id)
);
CREATE TABLE inv_movements (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    warehouse_id TEXT NOT NULL, item_id TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units <> 0), reason TEXT NOT NULL,
    purchase_id TEXT, actor_id TEXT NOT NULL, created_at TEXT NOT NULL,
    UNIQUE (organization_id, purchase_id),
    FOREIGN KEY (organization_id, warehouse_id) REFERENCES inv_warehouses(organization_id, id),
    FOREIGN KEY (organization_id, item_id) REFERENCES inv_items(organization_id, id),
    FOREIGN KEY (organization_id, purchase_id) REFERENCES inv_purchases(organization_id, id),
    FOREIGN KEY (organization_id, actor_id) REFERENCES memberships(organization_id, user_id)
);
CREATE INDEX inv_movements_balance ON inv_movements (organization_id, item_id, warehouse_id);

CREATE TABLE sales_orders (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    lead_id TEXT NOT NULL, customer_id TEXT NOT NULL, order_number TEXT NOT NULL, notes TEXT NOT NULL,
    total_minor BIGINT NOT NULL, currency TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('Draft', 'Confirmed', 'Fulfilled', 'Cancelled')),
    created_at TEXT NOT NULL, confirmed_at TEXT,
    UNIQUE (organization_id, lead_id), UNIQUE (organization_id, order_number),
    FOREIGN KEY (organization_id, lead_id, customer_id) REFERENCES leads(organization_id, id, customer_id)
);
CREATE INDEX sales_orders_forecast ON sales_orders (organization_id, currency, confirmed_at);

CREATE TABLE workspace_notices (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    recipient_id TEXT NOT NULL, title TEXT NOT NULL, message TEXT NOT NULL,
    route TEXT NOT NULL, created_at TEXT NOT NULL, read_at TEXT,
    FOREIGN KEY (organization_id, recipient_id) REFERENCES memberships(organization_id, user_id)
);
CREATE INDEX workspace_notices_recipient ON workspace_notices (organization_id, recipient_id, read_at, created_at);
CREATE TABLE workflow_rules (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    title TEXT NOT NULL, event TEXT NOT NULL, action TEXT NOT NULL,
    recipient_id TEXT NOT NULL, active INTEGER NOT NULL CHECK (active IN (0, 1)),
    UNIQUE (organization_id, id), UNIQUE (organization_id, event, action),
    FOREIGN KEY (organization_id, recipient_id) REFERENCES memberships(organization_id, user_id)
);
CREATE TABLE workflow_runs (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    rule_id TEXT NOT NULL, event TEXT NOT NULL, subject_id TEXT NOT NULL, outcome TEXT NOT NULL, created_at TEXT NOT NULL,
    UNIQUE (organization_id, rule_id, subject_id),
    FOREIGN KEY (organization_id, rule_id) REFERENCES workflow_rules(organization_id, id)
);

CREATE TABLE team_channels (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    name TEXT NOT NULL, description TEXT NOT NULL,
    UNIQUE (organization_id, id), UNIQUE (organization_id, name)
);
CREATE TABLE team_messages (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    channel_id TEXT NOT NULL, user_id TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL,
    FOREIGN KEY (organization_id, channel_id) REFERENCES team_channels(organization_id, id),
    FOREIGN KEY (organization_id, user_id) REFERENCES memberships(organization_id, user_id)
);
CREATE INDEX team_messages_channel ON team_messages (organization_id, channel_id, created_at);
CREATE TABLE team_meetings (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    title TEXT NOT NULL, starts_at TEXT NOT NULL, host_id TEXT NOT NULL, join_url TEXT NOT NULL,
    duration_minutes INTEGER NOT NULL, cancelled INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (organization_id, host_id) REFERENCES memberships(organization_id, user_id)
);
CREATE INDEX team_meetings_schedule ON team_meetings (organization_id, starts_at);

CREATE TABLE workspace_documents (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    title TEXT NOT NULL, owner_id TEXT NOT NULL, created_at TEXT NOT NULL,
    UNIQUE (organization_id, id),
    FOREIGN KEY (organization_id, owner_id) REFERENCES memberships(organization_id, user_id)
);
CREATE TABLE document_versions (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    document_id TEXT NOT NULL, version INTEGER NOT NULL, filename TEXT NOT NULL,
    content_base64 TEXT NOT NULL, size_bytes INTEGER NOT NULL, uploader_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('Draft', 'In review', 'Approved', 'Rejected')),
    reviewer_id TEXT, decision_reason TEXT NOT NULL,
    UNIQUE (organization_id, document_id, version),
    FOREIGN KEY (organization_id, document_id) REFERENCES workspace_documents(organization_id, id),
    FOREIGN KEY (organization_id, uploader_id) REFERENCES memberships(organization_id, user_id),
    FOREIGN KEY (organization_id, reviewer_id) REFERENCES memberships(organization_id, user_id)
);
CREATE TABLE document_shares (
    organization_id TEXT NOT NULL REFERENCES organizations(id),
    document_id TEXT NOT NULL, user_id TEXT NOT NULL,
    PRIMARY KEY (organization_id, document_id, user_id),
    FOREIGN KEY (organization_id, document_id) REFERENCES workspace_documents(organization_id, id),
    FOREIGN KEY (organization_id, user_id) REFERENCES memberships(organization_id, user_id)
);

CREATE TABLE it_assets (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    asset_tag TEXT NOT NULL, name TEXT NOT NULL, category TEXT NOT NULL, serial_number TEXT NOT NULL,
    assignee_id TEXT, status TEXT NOT NULL CHECK (status IN ('Available', 'Assigned', 'Maintenance', 'Retired')),
    UNIQUE (organization_id, id), UNIQUE (organization_id, asset_tag),
    FOREIGN KEY (organization_id, assignee_id) REFERENCES memberships(organization_id, user_id)
);
CREATE TABLE it_tickets (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    title TEXT NOT NULL, details TEXT NOT NULL, asset_id TEXT,
    requester_id TEXT NOT NULL, assignee_id TEXT, priority TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('Open', 'In progress', 'Resolved', 'Closed')),
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    FOREIGN KEY (organization_id, asset_id) REFERENCES it_assets(organization_id, id),
    FOREIGN KEY (organization_id, requester_id) REFERENCES memberships(organization_id, user_id),
    FOREIGN KEY (organization_id, assignee_id) REFERENCES memberships(organization_id, user_id)
);
CREATE INDEX it_tickets_org_requester ON it_tickets (organization_id, requester_id, status);
CREATE TABLE it_monitors (
    id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
    name TEXT NOT NULL, interval_seconds INTEGER NOT NULL, secret_hash TEXT NOT NULL,
    last_seen TEXT, signal TEXT, UNIQUE (organization_id, name)
);
