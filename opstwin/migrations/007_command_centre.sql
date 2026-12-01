CREATE TABLE command_targets (
 id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
 metric TEXT NOT NULL, unit TEXT NOT NULL, goal BIGINT NOT NULL, tolerance BIGINT NOT NULL,
 updated_by TEXT NOT NULL REFERENCES users(id), updated_at TEXT NOT NULL,
 UNIQUE (organization_id, metric, unit)
);
CREATE TABLE command_samples (
 id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
 user_id TEXT NOT NULL REFERENCES users(id), role TEXT NOT NULL, day TEXT NOT NULL,
 captured_at TEXT NOT NULL, payload TEXT NOT NULL,
 UNIQUE (organization_id, user_id, role, day)
);
CREATE TABLE command_exceptions (
 id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
 metric TEXT NOT NULL, unit TEXT NOT NULL, actual BIGINT NOT NULL, goal BIGINT NOT NULL,
 opened_at TEXT NOT NULL, last_seen_at TEXT NOT NULL, resolved_at TEXT
);
CREATE UNIQUE INDEX command_exceptions_open ON command_exceptions(organization_id, metric, unit) WHERE resolved_at IS NULL;
CREATE INDEX command_exceptions_period ON command_exceptions(organization_id, opened_at);
CREATE TABLE command_actions (
 id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
 created_by TEXT NOT NULL REFERENCES users(id), assignee_id TEXT NOT NULL REFERENCES users(id),
 title TEXT NOT NULL, brief TEXT NOT NULL, due_on TEXT NOT NULL, priority TEXT NOT NULL,
 exception_id TEXT, status TEXT NOT NULL, created_at TEXT NOT NULL, decided_at TEXT,
 decided_by TEXT REFERENCES users(id), decision TEXT, completed_at TEXT, outcome TEXT,
 UNIQUE (organization_id, id)
);
CREATE INDEX command_actions_scope ON command_actions(organization_id, assignee_id, status, due_on);
