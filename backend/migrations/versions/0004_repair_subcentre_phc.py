"""Repair legacy field registrations mapped to their sub-centre, not a PHC."""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    metadata = sa.MetaData()
    patients = sa.Table("patients", metadata, autoload_with=bind)
    facilities = sa.Table("facilities", metadata, autoload_with=bind)
    users = sa.Table("users", metadata, autoload_with=bind)
    origin = facilities.alias("origin")
    rows = bind.execute(sa.select(patients.c.id, patients.c.village, patients.c.district)
        .join(origin, patients.c.phc_id == origin.c.id)
        .join(users, patients.c.asha_id == users.c.id)
        .where(origin.c.facility_type == "SUB_CENTER", users.c.role.in_(["ASHA", "ANM"]),
               users.c.facility_id == origin.c.id)).mappings().all()
    for row in rows:
        village = (row["village"] or "").strip().lower()
        district = (row["district"] or "").strip().lower()
        if not village or not district:
            continue
        matches = bind.execute(sa.select(facilities.c.id).where(
            facilities.c.facility_type == "PHC", facilities.c.is_active.is_(True),
            sa.func.lower(sa.func.trim(facilities.c.village)) == village,
            sa.func.lower(sa.func.trim(facilities.c.district)) == district)).scalars().all()
        if len(matches) == 1:
            bind.execute(patients.update().where(patients.c.id == row["id"]).values(
                phc_id=matches[0], version=patients.c.version + 1,
                updated_at=sa.func.now()))


def downgrade():
    # Data correction cannot safely be reversed without the pre-upgrade backup.
    pass
