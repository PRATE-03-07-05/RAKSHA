"""Add password rotation, recorded duty status and reversible patient archive."""
from alembic import op
import sqlalchemy as sa
revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

def upgrade():
    for table, field, default in [("users", "must_change_password", False), ("users", "on_duty", True), ("patients", "archived", False)]:
        if field not in {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}:
            op.add_column(table, sa.Column(field, sa.Boolean(), nullable=False, server_default=sa.true() if default else sa.false()))

def downgrade():
    op.drop_column("patients", "archived")
    op.drop_column("users", "on_duty")
    op.drop_column("users", "must_change_password")
