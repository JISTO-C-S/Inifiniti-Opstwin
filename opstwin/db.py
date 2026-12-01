"""Transactional database access for SQLite and PostgreSQL."""
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

MIGRATIONS = Path(__file__).with_name("migrations")
MIGRATION_LOCK = 648312714
TENANT_TABLES = ("customers", "leads", "projects", "followups", "activity")
BUSINESS_TABLES = (
    "hr_employees", "hr_candidates", "hr_attendance", "hr_payroll", "project_milestones",
    "project_tasks", "project_resources", "inv_suppliers", "inv_warehouses", "inv_items",
    "inv_purchases", "inv_movements", "sales_orders", "workspace_notices", "workflow_rules",
    "workflow_runs", "team_channels", "team_messages", "team_meetings", "workspace_documents",
    "document_versions", "document_shares", "it_assets", "it_tickets", "it_monitors",
)
TENANT_POLICIES = {
    "postgres_tenant_policies": TENANT_TABLES,
    "postgres_business_policies": BUSINESS_TABLES,
    "postgres_command_policies": ("command_targets", "command_samples", "command_exceptions", "command_actions"),
    "postgres_prospect_policies": ("prospect_profiles", "prospect_runs", "prospect_events", "prospect_suppression"),
    "postgres_register_policies": ("business_records", "business_record_events"),
    "postgres_growth_policies": ("growth_records", "growth_events", "prospect_intake_batches"),
    "postgres_specialist_policies": ("specialist_records", "specialist_events", "specialist_tender_sources", "specialist_section_access"),
    "postgres_strategy_runtime_policies": ("strategy_objectives", "strategy_evidence", "strategy_scenarios",
        "strategy_results", "strategy_initiatives", "runtime_policy", "runtime_runs", "runtime_events"),
}


class Database:
    def __init__(self, url=None):
        self.url = str(url or os.environ.get("OPSTWIN_DATABASE_URL", "data/opstwin.db"))
        self.postgres = self.url.startswith(("postgresql://", "postgres://"))
        self.schema = os.environ.get("OPSTWIN_POSTGRES_SCHEMA")
        self.integrity_errors = (sqlite3.IntegrityError,)
        if self.postgres:
            import psycopg
            self.integrity_errors = (psycopg.IntegrityError,)
        else:
            Path(self.url).parent.mkdir(parents=True, exist_ok=True)

    def connect(self):
        if self.postgres:
            import psycopg
            from psycopg.rows import dict_row
            from psycopg.sql import Identifier, SQL

            connection = psycopg.connect(self.url, row_factory=dict_row, connect_timeout=10)
            if self.schema:
                try:
                    connection.execute(SQL("SET search_path TO {}").format(Identifier(self.schema)))
                    if connection.execute("SELECT current_schema() AS name").fetchone()["name"] != self.schema:
                        raise RuntimeError("The configured PostgreSQL schema is missing or inaccessible.")
                except BaseException:
                    connection.close()
                    raise
            return connection
        # FastAPI may use different worker threads across one request dependency.
        connection = sqlite3.connect(self.url, timeout=12, isolation_level=None, check_same_thread=False)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def transaction(self, *, write=False):
        connection = self.connect()
        try:
            unit = Transaction(connection, self.postgres)
            if not self.postgres:
                unit.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield unit
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def migrate(self):
        if not self.postgres:
            connection = self.connect()
            try:
                connection.execute("PRAGMA journal_mode = WAL")
            finally:
                connection.close()
        with self.transaction(write=True) as tx:
            if self.postgres:
                if tx.scalar("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user"):
                    raise RuntimeError("Use a non-superuser PostgreSQL role without BYPASSRLS.")
                # Per-database transaction lock serializes application startups.
                tx.execute("SELECT pg_advisory_xact_lock(?)", (MIGRATION_LOCK,))
            tx.execute("CREATE TABLE IF NOT EXISTS schema_versions (version TEXT PRIMARY KEY)")
            applied = {row["version"] for row in tx.all("SELECT version FROM schema_versions")}
            for file in sorted(MIGRATIONS.glob("*.sql")):
                if file.name in applied:
                    continue
                for statement in file.read_text(encoding="utf-8").split(";"):
                    if statement.strip():
                        tx.execute(statement)
                tx.execute("INSERT INTO schema_versions VALUES (?)", (file.name,))
            if self.postgres:
                for version, tables in TENANT_POLICIES.items():
                    if version in applied:
                        continue
                    for table in tables:
                        tx.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
                        tx.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
                        tx.execute(
                            f"CREATE POLICY tenant_scope ON {table} "
                            "USING (organization_id = current_setting('opstwin.organization_id', true)) "
                            "WITH CHECK (organization_id = current_setting('opstwin.organization_id', true))"
                        )
                    tx.execute("INSERT INTO schema_versions VALUES (?)", (version,))


class Transaction:
    def __init__(self, connection, postgres):
        self.connection = connection
        self.postgres = postgres

    def execute(self, sql, params=()):
        if self.postgres:
            return self.connection.execute(sql.replace("?", "%s"), params or None)
        return self.connection.execute(sql, params)

    def one(self, sql, params=()):
        row = self.execute(sql, params).fetchone()
        return dict(row) if row is not None else None

    def all(self, sql, params=()):
        return [dict(row) for row in self.execute(sql, params).fetchall()]

    def scalar(self, sql, params=()):
        return next(iter(self.one(sql, params).values()))

    def tenant(self, organization_id, *, lock=False):
        if self.postgres:
            self.execute("SELECT set_config('opstwin.organization_id', ?, true)", (organization_id,))
            if lock:
                self.execute("SELECT id FROM organizations WHERE id = ? FOR UPDATE", (organization_id,))
