from __future__ import annotations

import logging
import sys
from datetime import UTC, datetime

import sqlalchemy
from sqlalchemy import Column, DateTime, MetaData, String, Table, Text, select
from sqlalchemy.engine import Engine

from sentinel_agent.config import Settings
from sentinel_agent.store import metadata

logger = logging.getLogger("sentinel.migrations")

migrations_metadata = MetaData()

schema_migrations_table = Table(
    "schema_migrations",
    migrations_metadata,
    Column("version", String(64), primary_key=True),
    Column("description", Text, nullable=False),
    Column("applied_at", DateTime(timezone=True), nullable=False),
)

MIGRATIONS: list[tuple[str, str]] = [
    ("0001_initial_sentinel_tables", "Create core incidents and immutable audit_events tables."),
    (
        "0002_sentinel2_remediation_execution_postmortems",
        "Add remediations, github_prs, notification_deliveries, execution_requests, "
        "used_approval_nonces, execution_audit_events, and postmortems tables.",
    ),
]


def apply_migrations(engine: Engine) -> list[str]:
    """Idempotently create tables and record versioned schema migrations."""
    metadata.create_all(engine)
    migrations_metadata.create_all(engine)
    newly_applied: list[str] = []

    with engine.begin() as conn:
        rows = conn.execute(select(schema_migrations_table.c.version)).fetchall()
        existing: set[str] = {str(row[0]) for row in rows}
        now = datetime.now(UTC)
        for version, description in MIGRATIONS:
            if version in existing:
                continue
            conn.execute(
                schema_migrations_table.insert().values(
                    version=version,
                    description=description,
                    applied_at=now,
                )
            )
            newly_applied.append(version)
            logger.info("Applied database migration %s: %s", version, description)

    return newly_applied


def main() -> int:
    """CLI entrypoint for running database migrations (ECS task / CI / local)."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")
    settings = Settings()
    engine = sqlalchemy.create_engine(settings.effective_database_url, pool_pre_ping=True)
    try:
        applied = apply_migrations(engine)
        print(f"Database up to date (newly applied: {applied or 'none'}).")
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
