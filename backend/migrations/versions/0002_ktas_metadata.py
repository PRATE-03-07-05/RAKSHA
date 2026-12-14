"""Persist native KTAS predictions separately from workflow risk.

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    # 0001 uses current metadata on fresh databases; existing databases need ALTER.
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("assessments")}
    if "decision_support" not in columns:
        op.add_column("assessments", sa.Column("decision_support", sa.JSON(),
                                             nullable=False, server_default=sa.text("'{}'")))


def downgrade():
    op.drop_column("assessments", "decision_support")
