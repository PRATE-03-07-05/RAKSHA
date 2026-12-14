"""Add optional, expiring patient portal activation credentials."""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    # Revision 0001 builds current metadata on fresh installs; avoid duplicate columns.
    columns = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('patients')}
    if 'portal_invite_hash' not in columns:
        op.add_column('patients', sa.Column('portal_invite_hash', sa.String(64), nullable=True))
    if 'portal_invite_expires_at' not in columns:
        op.add_column('patients', sa.Column('portal_invite_expires_at', sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column('patients', 'portal_invite_expires_at')
    op.drop_column('patients', 'portal_invite_hash')
