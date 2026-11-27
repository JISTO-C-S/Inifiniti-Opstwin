"""Access-scoped CRM dashboard queries."""
from datetime import datetime, timedelta, timezone

from . import crm
from .models import timestamp


def summary(tx, who, currency):
    customer_scope, customer_args = crm.customer_scope(who)
    followup_scope, followup_args = crm.followup_scope(who)
    lead_where, lead_params = crm.active_lead_scope(who)
    now = datetime.now(timezone.utc)
    stage_data = tx.all(
        f"""SELECT l.stage, COUNT(*) AS count,
            COALESCE(SUM(CASE WHEN l.currency = ? THEN l.amount_minor ELSE 0 END), 0) AS amount_minor
            {crm.LEAD_FROM} WHERE {lead_where} GROUP BY l.stage""", (currency, *lead_params),
    )
    by_stage = {row["stage"]: row for row in stage_data}
    stages = [{"stage": stage, "count": by_stage.get(stage, {}).get("count", 0),
               "amount_minor": int(by_stage.get(stage, {}).get("amount_minor", 0))}
              for stage in ("New", "Contacted", "Won", "Lost")]
    counts = {row["stage"]: row["count"] for row in stages}
    accounts = tx.scalar(
        f"""SELECT COUNT(*) FROM customers c WHERE c.organization_id = ?
            AND c.archived_at IS NULL AND {customer_scope}""", (who.organization_id, *customer_args),
    )
    due = tx.scalar(
        f"""SELECT COUNT(*) {crm.FOLLOWUP_FROM} WHERE f.organization_id = ? AND {followup_scope}
            AND f.completed_at IS NULL AND f.due_at < ?""", (who.organization_id, *followup_args, timestamp(now)),
    )
    upcoming = tx.all(
        f"""SELECT {crm.FOLLOWUP_VIEW} {crm.FOLLOWUP_FROM}
            WHERE f.organization_id = ? AND {followup_scope} AND f.completed_at IS NULL
            AND f.due_at <= ? ORDER BY f.due_at, f.id LIMIT 4""",
        (who.organization_id, *followup_args, timestamp(now + timedelta(days=7))),
    )
    return {
        "open_leads": counts["New"] + counts["Contacted"], "customers": accounts,
        "won": counts["Won"], "lost": counts["Lost"], "overdue": due,
        "open_pipeline_amount_minor": sum(row["amount_minor"] for row in stages[:2]),
        "lead_attention": crm.lead_attention_counts(tx, who, now),
        "stages": stages, "currency": currency,
        "upcoming": upcoming, "recent": crm.leads(tx, who, "", None, None, 5, 0)["items"],
        "projects": crm.projects(tx, who, 3, 0),
    }
