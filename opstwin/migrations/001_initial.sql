CREATE TABLE organizations (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    timezone TEXT NOT NULL,
    currency TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE users (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE roles (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL
);
INSERT INTO roles (id, name) VALUES
    ('owner', 'Company Owner'), ('admin', 'Company Admin'),
    ('sales_manager', 'Sales Manager'), ('sales', 'Sales User'),
    ('project_manager', 'Project Manager'), ('employee', 'Employee');
CREATE TABLE memberships (
    organization_id TEXT NOT NULL REFERENCES organizations(id),
    user_id TEXT NOT NULL REFERENCES users(id),
    role TEXT NOT NULL REFERENCES roles(id),
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL,
    PRIMARY KEY (organization_id, user_id)
);
CREATE INDEX memberships_user ON memberships (user_id, active);
CREATE TABLE sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    organization_id TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    FOREIGN KEY (organization_id, user_id) REFERENCES memberships(organization_id, user_id)
);
CREATE INDEX sessions_expiry ON sessions (expires_at);
CREATE TABLE invitations (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL REFERENCES organizations(id),
    email TEXT NOT NULL,
    role TEXT NOT NULL REFERENCES roles(id),
    token_hash TEXT NOT NULL UNIQUE,
    invited_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    accepted_at TEXT,
    revoked_at TEXT,
    FOREIGN KEY (organization_id, invited_by) REFERENCES memberships(organization_id, user_id)
);
CREATE INDEX invitations_org ON invitations (organization_id, email);
CREATE TABLE customers (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL REFERENCES organizations(id),
    name TEXT NOT NULL,
    contact TEXT NOT NULL,
    email TEXT NOT NULL,
    phone TEXT NOT NULL,
    industry TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('Prospect', 'Active', 'Inactive')),
    notes TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    created_by TEXT NOT NULL,
    updated_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT,
    UNIQUE (organization_id, id),
    FOREIGN KEY (organization_id, owner_id) REFERENCES memberships(organization_id, user_id),
    FOREIGN KEY (organization_id, created_by) REFERENCES memberships(organization_id, user_id),
    FOREIGN KEY (organization_id, updated_by) REFERENCES memberships(organization_id, user_id)
);
CREATE INDEX customers_org_status ON customers (organization_id, archived_at, status, updated_at);
CREATE INDEX customers_org_owner ON customers (organization_id, owner_id);
CREATE TABLE leads (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL REFERENCES organizations(id),
    customer_id TEXT NOT NULL,
    title TEXT NOT NULL,
    stage TEXT NOT NULL CHECK (stage IN ('New', 'Contacted', 'Won', 'Lost')),
    source TEXT NOT NULL,
    amount_minor BIGINT NOT NULL CHECK (amount_minor >= 0),
    currency TEXT NOT NULL,
    assigned_to TEXT,
    notes TEXT NOT NULL,
    created_by TEXT NOT NULL,
    updated_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT,
    UNIQUE (organization_id, id),
    UNIQUE (organization_id, id, customer_id),
    FOREIGN KEY (organization_id, customer_id) REFERENCES customers(organization_id, id),
    FOREIGN KEY (organization_id, assigned_to) REFERENCES memberships(organization_id, user_id),
    FOREIGN KEY (organization_id, created_by) REFERENCES memberships(organization_id, user_id),
    FOREIGN KEY (organization_id, updated_by) REFERENCES memberships(organization_id, user_id)
);
CREATE INDEX leads_org_stage ON leads (organization_id, archived_at, stage, updated_at);
CREATE INDEX leads_org_assignee ON leads (organization_id, assigned_to, archived_at);
CREATE INDEX leads_org_customer ON leads (organization_id, customer_id);
CREATE TABLE projects (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL REFERENCES organizations(id),
    lead_id TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Planned',
    customer_name TEXT NOT NULL,
    customer_contact TEXT NOT NULL,
    customer_email TEXT NOT NULL,
    customer_phone TEXT NOT NULL,
    amount_minor BIGINT NOT NULL CHECK (amount_minor >= 0),
    currency TEXT NOT NULL,
    manager_id TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (organization_id, lead_id),
    FOREIGN KEY (organization_id, lead_id, customer_id) REFERENCES leads(organization_id, id, customer_id),
    FOREIGN KEY (organization_id, manager_id) REFERENCES memberships(organization_id, user_id),
    FOREIGN KEY (organization_id, created_by) REFERENCES memberships(organization_id, user_id)
);
CREATE INDEX projects_org_manager ON projects (organization_id, manager_id);
CREATE TABLE followups (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL REFERENCES organizations(id),
    customer_id TEXT NOT NULL,
    lead_id TEXT,
    title TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('Call', 'Email', 'Meeting', 'Task')),
    due_at TEXT NOT NULL,
    completed_at TEXT,
    completion_note TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (organization_id, customer_id) REFERENCES customers(organization_id, id),
    FOREIGN KEY (organization_id, lead_id, customer_id) REFERENCES leads(organization_id, id, customer_id),
    FOREIGN KEY (organization_id, created_by) REFERENCES memberships(organization_id, user_id)
);
CREATE INDEX followups_org_due ON followups (organization_id, completed_at, due_at);
CREATE INDEX followups_org_customer ON followups (organization_id, customer_id, lead_id);
CREATE TABLE activity (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL REFERENCES organizations(id),
    customer_id TEXT,
    lead_id TEXT,
    actor_id TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (organization_id, actor_id) REFERENCES memberships(organization_id, user_id),
    FOREIGN KEY (organization_id, customer_id) REFERENCES customers(organization_id, id),
    FOREIGN KEY (organization_id, lead_id, customer_id) REFERENCES leads(organization_id, id, customer_id),
    CHECK (lead_id IS NULL OR customer_id IS NOT NULL)
);
CREATE INDEX activity_org_time ON activity (organization_id, created_at);
CREATE INDEX activity_org_record ON activity (organization_id, customer_id, lead_id, created_at);
