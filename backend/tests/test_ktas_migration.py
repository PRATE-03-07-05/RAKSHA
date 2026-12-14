"""The incremental metadata migration preserves existing assessments."""
import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
import sqlalchemy as sa


def test_migration_supports_existing_and_fresh_schemas(monkeypatch):
    path = Path(__file__).resolve().parents[1] / "migrations/versions/0002_ktas_metadata.py"
    spec = importlib.util.spec_from_file_location("ktas_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE assessments (id VARCHAR(36) PRIMARY KEY)"))
        conn.execute(sa.text("INSERT INTO assessments(id) VALUES ('existing')"))
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(conn)))
        migration.upgrade()
        row = conn.execute(sa.text("SELECT id, decision_support FROM assessments")).one()
        assert row == ("existing", "{}")
        migration.upgrade()  # fresh 0001 already includes this column; no duplicate ALTER
        assert {c["name"] for c in sa.inspect(conn).get_columns("assessments")} == {"id", "decision_support"}
        migration.downgrade()
        assert conn.execute(sa.text("SELECT id FROM assessments")).scalar() == "existing"
    engine.dispose()
