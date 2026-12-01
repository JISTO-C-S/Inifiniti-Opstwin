CREATE TABLE specialist_records (
 id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
 kind TEXT NOT NULL, title TEXT NOT NULL, owner_id TEXT NOT NULL, created_by TEXT NOT NULL,
 stage TEXT NOT NULL, revision INTEGER NOT NULL, currency TEXT NOT NULL,
 customer_id TEXT, product_code TEXT, data TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 UNIQUE (organization_id, id),
 FOREIGN KEY (organization_id, owner_id) REFERENCES memberships(organization_id,user_id),
 FOREIGN KEY (organization_id, customer_id) REFERENCES customers(organization_id,id)
);
CREATE INDEX specialist_records_scope ON specialist_records(organization_id, kind, updated_at);
CREATE UNIQUE INDEX specialist_success_customer ON specialist_records(organization_id, customer_id) WHERE kind = 'success';
CREATE UNIQUE INDEX specialist_product_code ON specialist_records(organization_id, product_code) WHERE kind = 'products';
CREATE TABLE specialist_events (
 id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
 record_id TEXT NOT NULL, actor_id TEXT NOT NULL, revision INTEGER NOT NULL,
 action TEXT NOT NULL, reference TEXT, data TEXT NOT NULL, created_at TEXT NOT NULL,
 FOREIGN KEY (organization_id, record_id) REFERENCES specialist_records(organization_id,id)
);
CREATE INDEX specialist_events_scope ON specialist_events(organization_id, record_id, action, created_at);
CREATE UNIQUE INDEX specialist_evidence_reference ON specialist_events(organization_id, record_id, action, reference);
CREATE TABLE specialist_tender_sources (
 id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
 name TEXT NOT NULL, source_url TEXT NOT NULL, owner_id TEXT NOT NULL, last_checked_at TEXT,
 review_days INTEGER NOT NULL, created_at TEXT NOT NULL,
 UNIQUE (organization_id, source_url),
 FOREIGN KEY (organization_id, owner_id) REFERENCES memberships(organization_id,user_id)
);
CREATE TABLE specialist_section_access (
 organization_id TEXT NOT NULL REFERENCES organizations(id),
 record_id TEXT NOT NULL, user_id TEXT NOT NULL,
 PRIMARY KEY (organization_id, record_id, user_id),
 FOREIGN KEY (organization_id,record_id) REFERENCES specialist_records(organization_id,id),
 FOREIGN KEY (organization_id,user_id) REFERENCES memberships(organization_id,user_id)
);
CREATE UNIQUE INDEX specialist_tender_reference ON specialist_records(organization_id, product_code) WHERE kind = 'tenders';
