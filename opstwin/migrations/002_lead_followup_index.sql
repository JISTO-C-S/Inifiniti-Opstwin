CREATE INDEX followups_org_lead_open_due ON followups (organization_id, lead_id, due_at)
    WHERE completed_at IS NULL;
