"""Allow password resets to revoke existing sessions."""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    columns = sa.inspect(op.get_bind()).get_columns("users")
    if not any(column["name"] == "session_version" for column in columns):
        op.add_column("users", sa.Column("session_version", sa.Integer(),
                                         nullable=False, server_default="0"))


def downgrade():
    op.drop_column("users", "session_version")
