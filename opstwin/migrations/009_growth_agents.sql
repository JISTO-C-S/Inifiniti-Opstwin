CREATE TABLE growth_records (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL REFERENCES organizations(id),
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    stage TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    created_by TEXT NOT NULL,
    customer_id TEXT,
    lead_id TEXT,
    currency TEXT NOT NULL,
    details TEXT NOT NULL,
    revision INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (organization_id, id),
    FOREIGN KEY (organization_id, customer_id) REFERENCES customers(organization_id, id),
    FOREIGN KEY (organization_id, lead_id) REFERENCES leads(organization_id, id),
    FOREIGN KEY (organization_id, owner_id) REFERENCES memberships(organization_id, user_id)
);
CREATE INDEX growth_records_workspace ON growth_records(organization_id, kind, updated_at);
CREATE UNIQUE INDEX growth_account_customer ON growth_records(organization_id, customer_id) WHERE kind = 'accounts';
CREATE UNIQUE INDEX growth_deal_lead ON growth_records(organization_id, lead_id) WHERE kind = 'deals';

CREATE TABLE growth_events (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL REFERENCES organizations(id),
    record_id TEXT NOT NULL,
    action TEXT NOT NULL,
    lead_id TEXT,
    actor_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    details TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (organization_id, record_id) REFERENCES growth_records(organization_id, id),
    FOREIGN KEY (organization_id, lead_id) REFERENCES leads(organization_id, id)
);
CREATE UNIQUE INDEX growth_partner_referral ON growth_events(organization_id, lead_id) WHERE action = 'Referral';
CREATE INDEX growth_events_workspace ON growth_events(organization_id, record_id, created_at);

ALTER TABLE prospect_profiles ADD COLUMN criteria TEXT NOT NULL DEFAULT '{}';
ALTER TABLE prospect_runs ADD COLUMN intelligence TEXT NOT NULL DEFAULT '{}';
ALTER TABLE prospect_runs ADD COLUMN acquisition_cost BIGINT;
ALTER TABLE prospect_runs ADD COLUMN cost_currency TEXT;

CREATE TABLE prospect_intake_batches (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL REFERENCES organizations(id),
    request_id TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    created_by TEXT NOT NULL,
    profile_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    attempted INTEGER NOT NULL,
    duplicates INTEGER NOT NULL,
    results TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (organization_id, request_id)
);
