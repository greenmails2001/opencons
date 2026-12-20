"""Persist native registry approval independently of audit history."""

import sqlalchemy as sa
from alembic import op

revision = "n9ac03_registry_state"
down_revision = "n9ac02_scope_overrides"
branch_labels = None
depends_on = None

_TABLE = "oe_n9_access_registry_state"
_DDL = """
CREATE TABLE oe_n9_access_registry_state (
    slot INTEGER NOT NULL,
    marker VARCHAR(64) NOT NULL,
    namespace VARCHAR(36),
    approved_marker VARCHAR(64),
    fingerprint VARCHAR(64),
    approved_revision INTEGER,
    CONSTRAINT pk_oe_n9_access_registry_state PRIMARY KEY (slot),
    CONSTRAINT ck_oe_n9_access_registry_state_ck_n9_registry_singleton CHECK (slot = 1),
    CONSTRAINT ck_oe_n9_access_registry_state_ck_n9_registry_marker CHECK (marker ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_oe_n9_access_registry_state_ck_n9_registry_approval CHECK (
        (namespace IS NULL AND approved_marker IS NULL AND fingerprint IS NULL AND approved_revision IS NULL)
        OR (namespace IS NOT NULL AND approved_marker IS NOT NULL AND fingerprint IS NOT NULL
            AND approved_revision IS NOT NULL AND approved_revision > 0
            AND approved_marker ~ '^[0-9a-f]{64}$' AND fingerprint ~ '^[0-9a-f]{64}$')
    )
)
"""


def upgrade() -> None:
    connection = op.get_bind()
    if not sa.inspect(connection).has_table(_TABLE):
        op.execute(_DDL)
    inspector = sa.inspect(connection)
    columns = {column["name"]: (str(column["type"]), column["nullable"]) for column in inspector.get_columns(_TABLE)}
    if columns != {
        "slot": ("INTEGER", False),
        "marker": ("VARCHAR(64)", False),
        "namespace": ("VARCHAR(36)", True),
        "approved_marker": ("VARCHAR(64)", True),
        "fingerprint": ("VARCHAR(64)", True),
        "approved_revision": ("INTEGER", True),
    } or inspector.get_pk_constraint(_TABLE)["constrained_columns"] != ["slot"]:
        raise RuntimeError("N9 registry state schema drift")
    # Compare against the same frozen DDL parsed by PostgreSQL itself, so an
    # identically named but weakened CHECK cannot pass an upgrade.
    reference = "oe_n9_registry_contract_reference"
    connection.exec_driver_sql(_DDL.replace("CREATE TABLE " + _TABLE, "CREATE TEMP TABLE " + reference))
    try:

        def checks(table, schema=None):
            return {
                item["name"]: item["sqltext"]
                for item in sa.inspect(connection).get_check_constraints(table, schema=schema)
            }

        temp_schema = connection.scalar(sa.text("SELECT nspname FROM pg_namespace WHERE oid = pg_my_temp_schema()"))
        if checks(_TABLE) != checks(reference, temp_schema):
            raise RuntimeError("N9 registry state constraints drift")
    finally:
        connection.exec_driver_sql("DROP TABLE pg_temp." + reference)


def downgrade() -> None:
    connection = op.get_bind()
    connection.exec_driver_sql("LOCK TABLE oe_n9_access_user_policy IN ACCESS EXCLUSIVE MODE")
    if connection.scalar(sa.text("SELECT EXISTS (SELECT 1 FROM oe_n9_access_user_policy WHERE mode='MANAGED')")):
        raise RuntimeError("Managed policy exists; retain the native registry checkpoint")
    op.drop_table(_TABLE)
