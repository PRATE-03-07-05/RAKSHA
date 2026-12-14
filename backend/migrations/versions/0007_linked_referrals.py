"""Link onward referrals without rewriting earlier records."""
from alembic import op
import sqlalchemy as sa
revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

def upgrade():
    # SQLite tests and fresh databases created from current metadata also supported.
    if "parent_referral_id" not in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("referrals")}:
        with op.batch_alter_table("referrals") as batch:
            batch.add_column(sa.Column("parent_referral_id", sa.String(36), nullable=True))
            batch.create_foreign_key("fk_referral_parent", "referrals", ["parent_referral_id"], ["id"])
            batch.create_unique_constraint("uq_referral_parent", ["parent_referral_id"])

def downgrade():
    with op.batch_alter_table("referrals") as batch:
        batch.drop_constraint("uq_referral_parent", type_="unique")
        batch.drop_constraint("fk_referral_parent", type_="foreignkey")
        batch.drop_column("parent_referral_id")
