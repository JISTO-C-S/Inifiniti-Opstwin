CREATE TABLE strategy_objectives (
 id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
 title TEXT NOT NULL, rationale TEXT NOT NULL, parent_id TEXT, owner_id TEXT NOT NULL REFERENCES users(id),
 due_on TEXT NOT NULL, status TEXT NOT NULL, selected_scenario_id TEXT, decision TEXT, decided_by TEXT REFERENCES users(id),
 created_by TEXT NOT NULL REFERENCES users(id), created_at TEXT NOT NULL,
 UNIQUE (organization_id, id),
 FOREIGN KEY (organization_id, parent_id) REFERENCES strategy_objectives(organization_id, id)
);
CREATE TABLE strategy_evidence (
 id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
 objective_id TEXT NOT NULL, category TEXT NOT NULL, subject TEXT NOT NULL,
 finding TEXT NOT NULL, source TEXT NOT NULL, reference TEXT, quality TEXT NOT NULL, observed_on TEXT NOT NULL,
 recorded_by TEXT NOT NULL REFERENCES users(id), created_at TEXT NOT NULL,
 FOREIGN KEY (organization_id, objective_id) REFERENCES strategy_objectives(organization_id, id)
);
CREATE TABLE strategy_scenarios (
 id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
 objective_id TEXT NOT NULL, title TEXT NOT NULL, assumptions TEXT NOT NULL,
 investment BIGINT NOT NULL, expected_benefit BIGINT NOT NULL, currency TEXT NOT NULL,
 people_days INTEGER NOT NULL, created_at TEXT NOT NULL,
 UNIQUE (organization_id, objective_id, id),
 FOREIGN KEY (organization_id, objective_id) REFERENCES strategy_objectives(organization_id, id)
);
CREATE TABLE strategy_results (
 id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
 objective_id TEXT NOT NULL, title TEXT NOT NULL, unit TEXT NOT NULL, baseline TEXT NOT NULL,
 target TEXT NOT NULL, actual TEXT, source TEXT, observed_on TEXT,
 FOREIGN KEY (organization_id, objective_id) REFERENCES strategy_objectives(organization_id, id)
);
CREATE TABLE strategy_initiatives (
 id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
 objective_id TEXT NOT NULL, scenario_id TEXT, title TEXT NOT NULL, owner_id TEXT NOT NULL REFERENCES users(id),
 due_on TEXT NOT NULL, status TEXT NOT NULL, execution_run TEXT, outcome TEXT,
 actual_cost BIGINT, actual_benefit BIGINT, actual_source TEXT, currency TEXT NOT NULL, created_at TEXT NOT NULL, finished_at TEXT,
 FOREIGN KEY (organization_id, objective_id) REFERENCES strategy_objectives(organization_id, id),
 FOREIGN KEY (organization_id, objective_id, scenario_id) REFERENCES strategy_scenarios(organization_id, objective_id, id)
);
CREATE TABLE runtime_policy (
 id TEXT PRIMARY KEY, organization_id TEXT NOT NULL UNIQUE REFERENCES organizations(id),
 enabled INTEGER NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE runtime_runs (
 id TEXT NOT NULL, organization_id TEXT NOT NULL REFERENCES organizations(id),
 requester_id TEXT NOT NULL REFERENCES users(id), requester_role TEXT NOT NULL,
 workflow TEXT NOT NULL, request TEXT NOT NULL, subject_id TEXT,
 status TEXT NOT NULL, paused INTEGER NOT NULL DEFAULT 0, cursor INTEGER NOT NULL, steps_used INTEGER NOT NULL, retries INTEGER NOT NULL,
 step_limit INTEGER NOT NULL, deadline TEXT NOT NULL, created_at TEXT NOT NULL, finished_at TEXT,
 approver_id TEXT REFERENCES users(id), decision TEXT, result TEXT,
 PRIMARY KEY (organization_id, id)
);
CREATE TABLE runtime_events (
 id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
 run_id TEXT NOT NULL, sequence INTEGER NOT NULL, actor_id TEXT NOT NULL REFERENCES users(id),
 step TEXT NOT NULL, agent TEXT NOT NULL, outcome TEXT NOT NULL, detail TEXT NOT NULL, created_at TEXT NOT NULL,
 UNIQUE (organization_id, run_id, sequence),
 FOREIGN KEY (organization_id, run_id) REFERENCES runtime_runs(organization_id, id)
);
CREATE INDEX runtime_runs_recent ON runtime_runs(organization_id, created_at);
CREATE INDEX strategy_objective_due ON strategy_objectives(organization_id, due_on);
CREATE INDEX strategy_evidence_objective ON strategy_evidence(organization_id, objective_id);
CREATE INDEX strategy_results_objective ON strategy_results(organization_id, objective_id);
CREATE INDEX strategy_scenarios_objective ON strategy_scenarios(organization_id, objective_id);
CREATE INDEX strategy_initiatives_objective ON strategy_initiatives(organization_id, objective_id);
