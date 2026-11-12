"""Create or update the read-only role Grafana uses.

Runs after every ``alembic upgrade head`` (see the ``db-migrate`` service), so
the password always matches ``GRAFANA_DB_PASSWORD`` and new monitoring views
are granted automatically. The role can read the ``v_*`` views only, never
the underlying tables.

    python -m app.database.grafana_role
"""
from __future__ import annotations

import os

from sqlalchemy import create_engine, text

ROLE = "grafana_reader"


def monitoring_views(connection) -> list[str]:
    rows = connection.execute(
        text(
            "SELECT table_name FROM information_schema.views "
            "WHERE table_schema = current_schema() "
            "AND table_name LIKE 'v\\_%' ORDER BY table_name"
        )
    )
    return [row[0] for row in rows]


def ensure_grafana_reader(connection, password: str) -> list[str]:
    exists = connection.execute(
        text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": ROLE}
    ).first()
    # Role names and passwords cannot be bound parameters in DDL.
    quoted = "'" + password.replace("'", "''") + "'"
    verb = "ALTER" if exists else "CREATE"
    connection.execute(
        text(f"{verb} ROLE {ROLE} WITH LOGIN PASSWORD {quoted}")
    )
    connection.execute(text(f"GRANT USAGE ON SCHEMA public TO {ROLE}"))
    views = monitoring_views(connection)
    for view in views:
        connection.execute(text(f'GRANT SELECT ON "{view}" TO {ROLE}'))
    return views


def main() -> None:
    password = os.getenv("GRAFANA_DB_PASSWORD")
    if not password:
        raise SystemExit("GRAFANA_DB_PASSWORD must be set")
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.begin() as connection:
        views = ensure_grafana_reader(connection, password)
    print(f"{ROLE} can read {len(views)} views: {', '.join(views)}")


if __name__ == "__main__":
    main()
