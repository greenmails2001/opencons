# DDC-CWICR-OE: DataDrivenConstruction - OpenConstructionERP
"""Store ITS measurement templates and enforce approval and revision integrity.

Revision ID: itsqa01_test_approvals
Revises: vqlk01_quantity_link_inherit
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from app.modules.quality_concept.test_report_ddl import install_test_report_guards

revision = "itsqa01_test_approvals"
down_revision = "vqlk01_quantity_link_inherit"
branch_labels = None
depends_on = None

_REPORT = "oe_qconcept_stage_test_report"
_STAGE = "oe_qconcept_stage_def"
_ISSUE = "oe_commissioning_issue"

def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    json_type = JSONB() if conn.dialect.name == "postgresql" else sa.JSON()
    if "measurement_schemas" not in {col["name"] for col in inspector.get_columns(_STAGE)}:
        op.add_column(_STAGE, sa.Column("measurement_schemas", json_type, nullable=False, server_default="{}"))
    if "ncr_id" not in {col["name"] for col in inspector.get_columns(_ISSUE)}:
        op.add_column(_ISSUE, sa.Column("ncr_id", sa.String(36), nullable=True))
        op.create_foreign_key("fk_cx_issue_ncr", _ISSUE, "oe_ncr_ncr", ["ncr_id"], ["id"], ondelete="RESTRICT")
        op.create_unique_constraint("uq_oe_commissioning_issue_ncr_id", _ISSUE, ["ncr_id"])
    if not inspector.has_table(_REPORT):
        op.create_table(
            _REPORT,
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("stage_progress_id", sa.String(36), sa.ForeignKey("oe_qconcept_stage_progress.id"), nullable=False),
            sa.Column("revision_no", sa.Integer(), nullable=False),
            sa.Column("supersedes_id", sa.String(36), sa.ForeignKey(_REPORT + ".id")),
            sa.Column("ncr_id", sa.String(36), sa.ForeignKey("oe_ncr_ncr.id")),
            sa.Column("equipment_type", sa.String(80), nullable=False),
            sa.Column("state", sa.String(16), nullable=False),
            sa.Column("verdict", sa.String(8)),
            sa.Column("criteria", json_type, nullable=False),
            sa.Column("measurements", json_type, nullable=False),
            sa.Column("created_by", sa.String(36), nullable=False),
            sa.Column("reviewed_by", sa.String(36)),
            sa.Column("approved_by", sa.String(36)),
            sa.UniqueConstraint("stage_progress_id", "revision_no", name="uq_qc_test_stage_rev"),
            sa.UniqueConstraint("supersedes_id", name="uq_qc_test_supersedes"),
            sa.UniqueConstraint("ncr_id", name="uq_qc_test_ncr"),
            sa.CheckConstraint("revision_no > 0", name="qc_test_revision_positive"),
            sa.CheckConstraint(
                "state IN ('draft', 'submitted', 'reviewed', 'approved', 'superseded')", name="qc_test_state"
            ),
            sa.CheckConstraint("verdict IS NULL OR verdict IN ('passed', 'failed')", name="qc_test_verdict"),
            sa.CheckConstraint(
                "state <> 'approved' OR (verdict IS NOT NULL AND verdict = 'passed' AND approved_by IS NOT NULL)",
                name="qc_test_approved_passed",
            ),
            sa.CheckConstraint(
                "reviewed_by IS NULL OR reviewed_by <> created_by", name="qc_test_independent_review"
            ),
            sa.CheckConstraint(
                "approved_by IS NULL OR "
                "(reviewed_by IS NOT NULL AND approved_by <> reviewed_by AND approved_by <> created_by)",
                name="qc_test_independent_approval",
            ),
        )
    install_test_report_guards(conn)


def downgrade() -> None:
    op.drop_table(_REPORT)
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP FUNCTION IF EXISTS opencons_guard_stage_test_report()")
        op.execute("DROP FUNCTION IF EXISTS opencons_supersede_stage_test_report()")
    op.drop_column(_ISSUE, "ncr_id")
    op.drop_column(_STAGE, "measurement_schemas")
