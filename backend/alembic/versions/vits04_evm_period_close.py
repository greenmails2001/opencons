"""Persist the Full EVM period close register and enforce its workflow."""

import sqlalchemy as sa
from alembic import op

from app.modules.full_evm.period_close_ddl import install_period_close_guards, remove_period_close_guards
from app.modules.full_evm.period_close_models import ACTIVE_STATUS, LIFECYCLE, REFERENCE

revision = "vits04_evm_period_close"
down_revision = "vits03_evm_config"
branch_labels = None
depends_on = None

_TABLE = "oe_full_evm_period_close"


def upgrade() -> None:
    connection = op.get_bind()
    if not sa.inspect(connection).has_table(_TABLE):
        op.create_table(
            _TABLE,
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column(
                "measure_id",
                sa.String(36),
                sa.ForeignKey("oe_full_evm_measure.id", ondelete="RESTRICT"),
                nullable=False,
            ),
            sa.Column(
                "baseline_id",
                sa.String(36),
                sa.ForeignKey("oe_full_evm_baseline.id", ondelete="RESTRICT"),
                nullable=False,
            ),
            sa.Column("project_id", sa.String(36), nullable=False),
            sa.Column("data_date", sa.Date(), nullable=False),
            sa.Column("baseline_name", sa.String(255), nullable=False),
            sa.Column("currency", sa.String(3)),
            sa.Column("source", sa.String(24), nullable=False),
            sa.Column("ac_reference", sa.String(500), nullable=False),
            sa.Column("pv", sa.Numeric(18, 4), nullable=False),
            sa.Column("ev", sa.Numeric(18, 4), nullable=False),
            sa.Column("ac", sa.Numeric(18, 4), nullable=False),
            sa.Column("bac", sa.Numeric(18, 4), nullable=False),
            sa.Column("spi", sa.Numeric(12, 6)),
            sa.Column("cpi", sa.Numeric(12, 6)),
            sa.Column("requested_by", sa.String(36), nullable=False),
            sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("approved_by", sa.String(36)),
            sa.Column("approved_at", sa.DateTime(timezone=True)),
            sa.Column("rejected_by", sa.String(36)),
            sa.Column("rejected_at", sa.DateTime(timezone=True)),
            sa.Column("rejection_reason", sa.Text()),
            sa.Column("status", sa.String(16), nullable=False, server_default="submitted"),
            sa.CheckConstraint(LIFECYCLE, name="ck_full_evm_period_close_lifecycle"),
            sa.CheckConstraint(REFERENCE, name="ck_full_evm_period_close_reference"),
        )
    indexes = {index["name"] for index in sa.inspect(connection).get_indexes(_TABLE)}
    active_index = "uq_full_evm_period_close_active_date"
    if active_index not in indexes:
        op.create_index(
            active_index,
            _TABLE,
            ["project_id", "data_date"],
            unique=True,
            postgresql_where=sa.text(ACTIVE_STATUS),
            sqlite_where=sa.text(ACTIVE_STATUS),
        )
    for name, columns in (
        ("ix_full_evm_period_close_project_date", ["project_id", "data_date", "created_at"]),
        ("ix_full_evm_period_close_baseline", ["baseline_id"]),
        ("ix_full_evm_period_close_measure", ["measure_id"]),
    ):
        if name not in indexes:
            op.create_index(name, _TABLE, columns)
    install_period_close_guards(connection)


def downgrade() -> None:
    remove_period_close_guards(op.get_bind())
    op.drop_table(_TABLE)
