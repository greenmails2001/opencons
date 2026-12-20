"""Persist Schedule EVM policy, templates, and change history."""

import sqlalchemy as sa
from alembic import op

from app.modules.schedule.evm_config_ddl import install_evm_change_guard, remove_evm_change_guard_function

revision = "vits03_evm_config"
down_revision = "vits02_evm_station"
branch_labels = None
depends_on = None

_ACTIVITY = "oe_schedule_activity"
_STEP = "oe_schedule_activity_step"
_POLICY = "oe_schedule_evm_config"
_TEMPLATE = "oe_schedule_evm_template"
_CHANGE = "oe_schedule_evm_change"
_METHODS = "('linear', 'milestone', 'zero_hundred')"
_COMPLETION = f"ck_{_ACTIVITY}_ck_schedule_activity_evm_completion"
_WBS_POLICY = f"ck_{_ACTIVITY}_ck_schedule_activity_evm_wbs_method"
_STEP_MILESTONE = f"ck_{_STEP}_ck_sched_step_evm_only_milestone"
_CHANGE_INDEX = "ix_sched_evm_change_project_date"


def _base_columns():
    return (
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def _project_column():
    return sa.Column(
        "project_id", sa.String(36), sa.ForeignKey("oe_projects_project.id", ondelete="CASCADE"), nullable=False
    )


def _columns(table):
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table)}


def _checks(table):
    return {check["name"] for check in sa.inspect(op.get_bind()).get_check_constraints(table)}


def upgrade() -> None:
    activity_columns = _columns(_ACTIVITY)
    activity_checks = _checks(_ACTIVITY)
    if "evm_inherit" not in activity_columns:
        # Historical rows keep their currently stored method on upgrade.
        op.add_column(_ACTIVITY, sa.Column("evm_inherit", sa.Boolean(), server_default=sa.false(), nullable=False))
    if "evm_wbs_method" not in activity_columns:
        op.add_column(_ACTIVITY, sa.Column("evm_wbs_method", sa.String(16)))
    if _COMPLETION in activity_checks:
        op.drop_constraint(op.f(_COMPLETION), _ACTIVITY, type_="check")
    if _WBS_POLICY not in activity_checks:
        op.create_check_constraint(
            op.f(_WBS_POLICY),
            _ACTIVITY,
            f"evm_wbs_method IS NULL OR (activity_type = 'summary' AND evm_wbs_method IN {_METHODS})",
        )
    if "evm_only" not in _columns(_STEP):
        op.add_column(_STEP, sa.Column("evm_only", sa.Boolean(), server_default=sa.false(), nullable=False))
    if _STEP_MILESTONE not in _checks(_STEP):
        op.create_check_constraint(op.f(_STEP_MILESTONE), _STEP, "NOT evm_only OR is_milestone")

    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if _POLICY not in tables:
        op.create_table(
            _POLICY,
            *_base_columns(),
            _project_column(),
            sa.Column("method", sa.String(16), nullable=False),
            sa.UniqueConstraint("project_id", name="uq_sched_evm_config_project"),
            sa.CheckConstraint(f"method IN {_METHODS}", name="ck_sched_evm_config_method"),
        )
    if _TEMPLATE not in tables:
        op.create_table(
            _TEMPLATE,
            *_base_columns(),
            _project_column(),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("steps", sa.JSON(), nullable=False),
            sa.UniqueConstraint("project_id", "name", name="uq_sched_evm_template_name"),
        )
    if _CHANGE not in tables:
        op.create_table(
            _CHANGE,
            *_base_columns(),
            _project_column(),
            sa.Column("schedule_id", sa.String(36), sa.ForeignKey("oe_schedule_schedule.id", ondelete="CASCADE")),
            sa.Column("actor_id", sa.String(36), nullable=False),
            sa.Column("kind", sa.String(16), nullable=False),
            sa.Column("effective_on", sa.Date(), nullable=False),
            sa.Column("undo_of_id", sa.String(36), sa.ForeignKey(f"{_CHANGE}.id", ondelete="CASCADE")),
            sa.Column("changed_count", sa.Integer(), nullable=False),
            sa.Column("action", sa.JSON(), nullable=False),
            sa.Column("before_state", sa.JSON(), nullable=False),
            sa.Column("after_state", sa.JSON(), nullable=False),
            sa.Column("prior_rows", sa.JSON(), nullable=False),
            sa.UniqueConstraint("undo_of_id", name="uq_sched_evm_change_undo"),
            sa.CheckConstraint("changed_count >= 0", name="ck_sched_evm_change_count"),
        )
    indexes = {index["name"] for index in sa.inspect(op.get_bind()).get_indexes(_CHANGE)}
    if _CHANGE_INDEX not in indexes:
        op.create_index(_CHANGE_INDEX, _CHANGE, ["project_id", "effective_on", "created_at"])
    install_evm_change_guard(op.get_bind())


def downgrade() -> None:
    op.drop_table(_CHANGE)
    remove_evm_change_guard_function(op.get_bind())
    op.drop_table(_TEMPLATE)
    op.drop_table(_POLICY)
    op.drop_constraint(op.f(_STEP_MILESTONE), _STEP, type_="check")
    op.execute(sa.text(f"DELETE FROM {_STEP} WHERE evm_only"))
    op.drop_column(_STEP, "evm_only")
    op.drop_constraint(op.f(_WBS_POLICY), _ACTIVITY, type_="check")
    op.drop_column(_ACTIVITY, "evm_wbs_method")
    op.drop_column(_ACTIVITY, "evm_inherit")
    op.execute(sa.text(f"UPDATE {_ACTIVITY} SET evm_completed_on = NULL WHERE evm_method <> 'zero_hundred'"))
    op.create_check_constraint(op.f(_COMPLETION), _ACTIVITY, "evm_completed_on IS NULL OR evm_method = 'zero_hundred'")
