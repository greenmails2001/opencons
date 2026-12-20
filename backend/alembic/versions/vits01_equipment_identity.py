# DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
"""Add ITS identities to the fleet register.

Revision ID: vits01_equipment_identity
Revises: itsqa01_test_approvals
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import INET, MACADDR

revision = "vits01_equipment_identity"
down_revision = "itsqa01_test_approvals"
branch_labels = None
depends_on = None

_PARENT = "oe_equipment_equipment"
_TABLE = "oe_equipment_its"


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table(_TABLE):
        return
    # Existing sites can have a native UUID parent from the old equipment
    # migration or a varchar parent from ORM bootstrap.
    parent_id_type = next(column["type"] for column in inspector.get_columns(_PARENT) if column["name"] == "id")
    op.create_table(
        _TABLE,
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("equipment_id", parent_id_type, nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("mac_address", MACADDR()),
        sa.Column("ip_address", INET()),
        sa.Column("co_reference", sa.String(150)),
        sa.Column("cq_reference", sa.String(150)),
        sa.Column("calibration_expires_on", sa.Date()),
        sa.Column("station_chainage_m", sa.Numeric(12, 3)),
        sa.Column("latitude", sa.Numeric(10, 7)),
        sa.Column("longitude", sa.Numeric(10, 7)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["equipment_id"], [f"{_PARENT}.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("equipment_id", name="uq_oe_equipment_its_equipment_id"),
        sa.UniqueConstraint("mac_address", name="uq_oe_equipment_its_mac_address"),
        sa.CheckConstraint(
            "kind IN ('camera_anpr', 'wim_sensor', 'plc_cabinet', 'other')", name=op.f("ck_oe_equipment_its_kind")
        ),
        sa.CheckConstraint(
            "masklen(ip_address) = CASE family(ip_address) WHEN 4 THEN 32 ELSE 128 END",
            name=op.f("ck_oe_equipment_its_host_address"),
        ),
        sa.CheckConstraint(
            "station_chainage_m >= 0 AND station_chainage_m <= 999999999.999",
            name=op.f("ck_oe_equipment_its_station_chainage"),
        ),
        sa.CheckConstraint(
            "(latitude IS NULL AND longitude IS NULL) OR "
            "(latitude IS NOT NULL AND longitude IS NOT NULL AND latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180)",
            name=op.f("ck_oe_equipment_its_gps_pair"),
        ),
    )
    op.create_index("ix_oe_equipment_its_calibration_expires_on", _TABLE, ["calibration_expires_on"])


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table(_TABLE):
        op.drop_table(_TABLE)
