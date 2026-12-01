CREATE TABLE prospect_profiles (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL REFERENCES organizations(id),
    name TEXT NOT NULL,
    industry TEXT NOT NULL,
    region TEXT NOT NULL,
    revenue_target_minor BIGINT NOT NULL,
    currency TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    UNIQUE (organization_id, id)
);

CREATE TABLE prospect_runs (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL REFERENCES organizations(id),
    profile_id TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES users(id),
    request_id TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    workflow_version INTEGER NOT NULL,
    company TEXT NOT NULL,
    company_key TEXT NOT NULL,
    recipient TEXT NOT NULL,
    source_url TEXT NOT NULL,
    source_date TEXT NOT NULL,
    industry TEXT NOT NULL,
    region TEXT NOT NULL,
    evidence TEXT NOT NULL,
    contact_allowed INTEGER NOT NULL,
    score INTEGER NOT NULL,
    score_checks TEXT NOT NULL,
    draft TEXT NOT NULL,
    revision INTEGER NOT NULL,
    state TEXT NOT NULL,
    paused INTEGER NOT NULL DEFAULT 0,
    approval_hash TEXT,
    approved_by TEXT REFERENCES users(id),
    expires_at TEXT,
    sent_reference TEXT,
    response_kind TEXT,
    response_evidence TEXT,
    crm_lead_id TEXT,
    crm_followup_id TEXT,
    meeting_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (organization_id, request_id),
    UNIQUE (organization_id, id),
    FOREIGN KEY (organization_id, profile_id) REFERENCES prospect_profiles (organization_id, id)
);
CREATE INDEX prospect_run_list ON prospect_runs (organization_id, updated_at, id);
CREATE INDEX prospect_run_company ON prospect_runs (organization_id, company_key);
CREATE INDEX prospect_run_recipient ON prospect_runs (organization_id, recipient);

CREATE TABLE prospect_events (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL REFERENCES organizations(id),
    run_id TEXT NOT NULL,
    actor_id TEXT NOT NULL REFERENCES users(id),
    action TEXT NOT NULL,
    detail TEXT NOT NULL,
    evidence TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (organization_id, run_id) REFERENCES prospect_runs (organization_id, id)
);
CREATE INDEX prospect_events_run ON prospect_events (organization_id, run_id, created_at, id);

CREATE TABLE prospect_suppression (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL REFERENCES organizations(id),
    recipient TEXT NOT NULL,
    actor_id TEXT NOT NULL REFERENCES users(id),
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (organization_id, recipient)
);
