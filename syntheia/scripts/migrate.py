from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine

from apps.api.config import get_settings

settings = get_settings()
engine = create_engine(settings.database_url, future=True)


def run_migrations() -> None:
    migration_paths = sorted(Path("migrations").glob("*.sql"))
    if not migration_paths:
        print("No migrations found")
        return
    with engine.begin() as conn:
        for path in migration_paths:
            sql = path.read_text(encoding="utf-8")
            conn.exec_driver_sql(sql)
            print(f"Applied {path.name}")
    print("Migrations applied")


if __name__ == "__main__":
    run_migrations()
