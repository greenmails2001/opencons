"""Add schedule EVM methods, dated progress steps, and station locations."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "vits02_evm_station"
down_revision: str | Sequence[str] | None = "vits01_equipment_identity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ACTIVITY = "oe_schedule_activity"
_STEP = "oe_schedule_activity_step"
_LOCATIONS = (
    (_ACTIVITY, "schedule_id", "ix_oe_schedule_activity_schedule_station"),
    ("oe_geo_survey_capture", "project_id", "ix_oe_geo_survey_capture_project_station"),
)
_GPS_CHECK = (
    "(latitude IS NULL AND longitude IS NULL) OR "
    "(latitude IS NOT NULL AND longitude IS NOT NULL "
    "AND latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180)"
)


def _add_fields(table: str, columns: tuple[sa.Column, ...], checks: dict[str, str]) -> None:
    inspector = sa.inspect(op.get_bind())
    existing_columns = {column["name"] for column in inspector.get_columns(table)}
    existing_checks = {constraint["name"] for constraint in inspector.get_check_constraints(table)}
    for column in columns:
        if column.name not in existing_columns:
            op.add_column(table, column)
    for name, expression in checks.items():
        if name not in existing_checks:
            op.create_check_constraint(op.f(name), table, expression)


def upgrade() -> None:
    _add_fields(
        _ACTIVITY,
        (
            sa.Column("evm_method", sa.String(16), server_default="linear", nullable=False),
            sa.Column("evm_completed_on", sa.Date()),
        ),
        {
            f"ck_{_ACTIVITY}_ck_schedule_activity_evm_method": "evm_method IN ('linear', 'milestone', 'zero_hundred')",
            f"ck_{_ACTIVITY}_ck_schedule_activity_evm_completion": "evm_completed_on IS NULL OR evm_method = 'zero_hundred'",
        },
    )
    _add_fields(
        _STEP,
        (sa.Column("planned_on", sa.Date()), sa.Column("completed_on", sa.Date())),
        {
            f"ck_{_STEP}_ck_sched_step_evm_completion": "completed_on IS NULL OR (is_milestone AND percent_complete = 100)",
        },
    )
    for table, scope, index in _LOCATIONS:
        _add_fields(
            table,
            (
                sa.Column("station_chainage_m", sa.Numeric(12, 3)),
                sa.Column("latitude", sa.Numeric(10, 7)),
                sa.Column("longitude", sa.Numeric(10, 7)),
            ),
            {
                f"ck_{table}_ck_{table}_station": "station_chainage_m >= 0 AND station_chainage_m <= 999999999.999",
                f"ck_{table}_ck_{table}_gps": _GPS_CHECK,
            },
        )
        existing_indexes = {entry["name"] for entry in sa.inspect(op.get_bind()).get_indexes(table)}
        if index not in existing_indexes:
            op.create_index(index, table, [scope, "station_chainage_m"])


def downgrade() -> None:
    for table, _scope, index in reversed(_LOCATIONS):
        op.drop_index(index, table_name=table)
        op.drop_constraint(op.f(f"ck_{table}_ck_{table}_gps"), table, type_="check")
        op.drop_constraint(op.f(f"ck_{table}_ck_{table}_station"), table, type_="check")
        for column in ("longitude", "latitude", "station_chainage_m"):
            op.drop_column(table, column)
    op.drop_constraint(op.f(f"ck_{_STEP}_ck_sched_step_evm_completion"), _STEP, type_="check")
    op.drop_column(_STEP, "completed_on")
    op.drop_column(_STEP, "planned_on")
    op.drop_constraint(op.f(f"ck_{_ACTIVITY}_ck_schedule_activity_evm_completion"), _ACTIVITY, type_="check")
    op.drop_constraint(op.f(f"ck_{_ACTIVITY}_ck_schedule_activity_evm_method"), _ACTIVITY, type_="check")
    op.drop_column(_ACTIVITY, "evm_completed_on")
    op.drop_column(_ACTIVITY, "evm_method")
