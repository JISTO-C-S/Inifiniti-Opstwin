CREATE TABLE business_records (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    register_key TEXT NOT NULL,
    title TEXT NOT NULL,
    stage TEXT NOT NULL,
    due_on TEXT,
    details TEXT NOT NULL,
    notes TEXT NOT NULL,
    currency TEXT NOT NULL,
    author_id TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX business_register_lookup ON business_records (organization_id, register_key, stage, updated_at, id);
CREATE INDEX business_register_author ON business_records (organization_id, register_key, author_id);
CREATE TABLE business_record_events (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    record_id TEXT NOT NULL REFERENCES business_records(id) ON DELETE CASCADE,
    actor_id TEXT NOT NULL REFERENCES users(id),
    event TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX business_record_history ON business_record_events (organization_id, record_id, created_at, id);
