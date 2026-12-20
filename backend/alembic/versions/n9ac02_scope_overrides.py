"""Add scoped N9 Group and assignment policy metadata."""

import sqlalchemy as sa
from alembic import op

revision = "n9ac02_scope_overrides"
down_revision = "n9ac01_bounded_profiles"
branch_labels = None
depends_on = None

_ASSIGNMENT = "oe_n9_access_group_profile"
_POLICY = "oe_n9_access_user_policy"
_SCOPE = "oe_n9_access_group_scope"
_OVERRIDE = "oe_n9_access_group_override"
_MODE_CHECK = "ck_oe_n9_access_group_profile_ck_n9_assignment_scope_mode"

_SCOPE_DDL = """
CREATE TABLE oe_n9_access_group_scope (
    group_id VARCHAR(36) NOT NULL,
    assignment_profile_id VARCHAR(36),
    project_id VARCHAR(36) NOT NULL,
    tenant_id VARCHAR(36) NOT NULL,
    id VARCHAR(36) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_oe_n9_access_group_scope PRIMARY KEY (id),
    CONSTRAINT fk_n9_scope_group FOREIGN KEY(tenant_id, group_id) REFERENCES oe_n9_access_group (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_n9_scope_assignment FOREIGN KEY(tenant_id, group_id, assignment_profile_id) REFERENCES oe_n9_access_group_profile (tenant_id, group_id, profile_id) ON DELETE RESTRICT,
    CONSTRAINT ck_oe_n9_access_group_scope_ck_n9_scope_namespace CHECK (tenant_id ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' AND tenant_id <> '00000000-0000-0000-0000-000000000000'),
    CONSTRAINT fk_n9_scope_project FOREIGN KEY(project_id) REFERENCES oe_projects_project (id) ON DELETE RESTRICT
)
"""

_OVERRIDE_DDL = """
CREATE TABLE oe_n9_access_group_override (
    group_id VARCHAR(36) NOT NULL,
    kind VARCHAR(16) NOT NULL,
    key VARCHAR(255) NOT NULL,
    access_level VARCHAR(16),
    tenant_id VARCHAR(36) NOT NULL,
    id VARCHAR(36) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_oe_n9_access_group_override PRIMARY KEY (id),
    CONSTRAINT uq_n9_group_override UNIQUE (tenant_id, group_id, kind, key),
    CONSTRAINT fk_n9_override_group FOREIGN KEY(tenant_id, group_id) REFERENCES oe_n9_access_group (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT ck_oe_n9_access_group_override_ck_n9_override_namespace CHECK (tenant_id ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' AND tenant_id <> '00000000-0000-0000-0000-000000000000'),
    CONSTRAINT ck_oe_n9_access_group_override_ck_n9_override_key CHECK (length(btrim(key)) > 0),
    CONSTRAINT ck_oe_n9_access_group_override_ck_n9_override_value CHECK ((kind = 'DENY_PERMISSION' AND access_level IS NULL) OR (kind = 'MODULE_CAP' AND access_level IS NOT NULL AND access_level IN ('NONE','VIEW','EDIT','FULL')))
)
"""

_SCOPE_INDEXES = {
    "uq_n9_scope_assignment_project": (
        "CREATE UNIQUE INDEX uq_n9_scope_assignment_project"
        " ON oe_n9_access_group_scope (tenant_id, group_id, assignment_profile_id, project_id)"
        " WHERE assignment_profile_id IS NOT NULL"
    ),
    "uq_n9_scope_group_project": (
        "CREATE UNIQUE INDEX uq_n9_scope_group_project"
        " ON oe_n9_access_group_scope (tenant_id, group_id, project_id)"
        " WHERE assignment_profile_id IS NULL"
    ),
}
_NATIVE_INDEXES = (
    (_SCOPE, ("assignment_profile_id",)),
    (_SCOPE, ("group_id",)),
    (_SCOPE, ("project_id",)),
    (_SCOPE, ("project_id", "created_at")),
    (_OVERRIDE, ("group_id",)),
)


_REQUIRED_SCHEMA = {
    "oe_n9_access_group_override": {
        "checks": {
            "ck_oe_n9_access_group_override_ck_n9_override_key": "length(btrim(key::text))>0",
            "ck_oe_n9_access_group_override_ck_n9_override_namespace": "tenant_id::text~'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'::textANDtenant_id::text<>'00000000-0000-0000-0000-000000000000'::text",
            "ck_oe_n9_access_group_override_ck_n9_override_value": "kind::text='DENY_PERMISSION'::textANDaccess_levelISNULLORkind::text='MODULE_CAP'::textANDaccess_levelISNOTNULLAND(access_level::text=ANY(ARRAY['NONE'::charactervarying,'VIEW'::charactervarying,'EDIT'::charactervarying,'FULL'::charactervarying]::text[]))",
        },
        "columns": {
            "access_level": ["VARCHAR(16)", True, None],
            "created_at": ["TIMESTAMP", False, "now()"],
            "group_id": ["VARCHAR(36)", False, None],
            "id": ["VARCHAR(36)", False, None],
            "key": ["VARCHAR(255)", False, None],
            "kind": ["VARCHAR(16)", False, None],
            "tenant_id": ["VARCHAR(36)", False, None],
            "updated_at": ["TIMESTAMP", False, "now()"],
        },
        "fks": {
            "fk_n9_override_group": [["tenant_id", "group_id"], "oe_n9_access_group", ["tenant_id", "id"], "RESTRICT"]
        },
        "indexes": {
            "ix_oe_n9_access_group_override_group_id": [["group_id"], False, ""],
            "uq_n9_group_override": [["tenant_id", "group_id", "kind", "key"], True, ""],
        },
        "pk": ["id"],
        "unique": {"uq_n9_group_override": ["tenant_id", "group_id", "kind", "key"]},
    },
    "oe_n9_access_group_profile": {
        "check": "scope_mode::text=ANY(ARRAY['PROJECT_SET'::charactervarying,'NATIVE_ACCESSIBLE'::charactervarying]::text[])",
        "column": ["VARCHAR(20)", False, "'NATIVE_ACCESSIBLE'::character varying"],
    },
    "oe_n9_access_group_scope": {
        "checks": {
            "ck_oe_n9_access_group_scope_ck_n9_scope_namespace": "tenant_id::text~'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'::textANDtenant_id::text<>'00000000-0000-0000-0000-000000000000'::text"
        },
        "columns": {
            "assignment_profile_id": ["VARCHAR(36)", True, None],
            "created_at": ["TIMESTAMP", False, "now()"],
            "group_id": ["VARCHAR(36)", False, None],
            "id": ["VARCHAR(36)", False, None],
            "project_id": ["VARCHAR(36)", False, None],
            "tenant_id": ["VARCHAR(36)", False, None],
            "updated_at": ["TIMESTAMP", False, "now()"],
        },
        "fks": {
            "fk_n9_scope_assignment": [
                ["tenant_id", "group_id", "assignment_profile_id"],
                "oe_n9_access_group_profile",
                ["tenant_id", "group_id", "profile_id"],
                "RESTRICT",
            ],
            "fk_n9_scope_group": [["tenant_id", "group_id"], "oe_n9_access_group", ["tenant_id", "id"], "RESTRICT"],
            "fk_n9_scope_project": [["project_id"], "oe_projects_project", ["id"], "RESTRICT"],
        },
        "indexes": {
            "ix_oe_n9_access_group_scope_assignment_profile_id": [["assignment_profile_id"], False, ""],
            "ix_oe_n9_access_group_scope_group_id": [["group_id"], False, ""],
            "ix_oe_n9_access_group_scope_project_id": [["project_id"], False, ""],
            "ix_oe_n9_access_group_scope_project_id_created_at": [["project_id", "created_at"], False, ""],
            "uq_n9_scope_assignment_project": [
                ["tenant_id", "group_id", "assignment_profile_id", "project_id"],
                True,
                "(assignment_profile_id IS NOT NULL)",
            ],
            "uq_n9_scope_group_project": [
                ["tenant_id", "group_id", "project_id"],
                True,
                "(assignment_profile_id IS NULL)",
            ],
        },
        "pk": ["id"],
        "unique": {},
    },
}


def scope_contract(connection):
    """Inspect the P1-only contract, including foreign-key and index definitions."""
    inspector = sa.inspect(connection)

    def column(col):
        return [str(col["type"]), col["nullable"], col["default"]]

    def check(item):
        return "".join(item["sqltext"].split())

    assignment = {
        "column": column(next(c for c in inspector.get_columns(_ASSIGNMENT) if c["name"] == "scope_mode")),
        "check": next(check(c) for c in inspector.get_check_constraints(_ASSIGNMENT) if c["name"] == _MODE_CHECK),
    }
    result = {_ASSIGNMENT: assignment}
    for table in (_SCOPE, _OVERRIDE):
        result[table] = {
            "columns": {c["name"]: column(c) for c in inspector.get_columns(table)},
            "pk": inspector.get_pk_constraint(table)["constrained_columns"],
            "checks": {c["name"]: check(c) for c in inspector.get_check_constraints(table)},
            "unique": {c["name"]: c["column_names"] for c in inspector.get_unique_constraints(table)},
            "fks": {
                c["name"]: [
                    c["constrained_columns"],
                    c["referred_table"],
                    c["referred_columns"],
                    c["options"].get("ondelete"),
                ]
                for c in inspector.get_foreign_keys(table)
            },
            "indexes": {
                c["name"]: [c["column_names"], c["unique"], c["dialect_options"].get("postgresql_where") or ""]
                for c in inspector.get_indexes(table)
            },
        }
    return result


def upgrade() -> None:
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    existing = set(inspector.get_table_names())
    if _ASSIGNMENT not in existing:
        raise RuntimeError("Install the N9 P0 schema before adding scopes")
    columns = {col["name"]: col for col in inspector.get_columns(_ASSIGNMENT)}
    if "scope_mode" not in columns:
        op.add_column(
            _ASSIGNMENT,
            sa.Column("scope_mode", sa.String(20), server_default="NATIVE_ACCESSIBLE", nullable=False),
        )
    elif columns["scope_mode"]["nullable"] or str(columns["scope_mode"]["type"]) != "VARCHAR(20)":
        raise RuntimeError("N9 assignment scope column does not match its contract")
    if _MODE_CHECK not in {item["name"] for item in inspector.get_check_constraints(_ASSIGNMENT)}:
        op.create_check_constraint(op.f(_MODE_CHECK), _ASSIGNMENT, "scope_mode IN ('PROJECT_SET','NATIVE_ACCESSIBLE')")
    for table, ddl in ((_SCOPE, _SCOPE_DDL), (_OVERRIDE, _OVERRIDE_DDL)):
        if table not in existing:
            op.execute(ddl)
    indexes = {item["name"] for item in sa.inspect(connection).get_indexes(_SCOPE)}
    for name, ddl in _SCOPE_INDEXES.items():
        if name not in indexes:
            op.execute(ddl)
    for table, columns in _NATIVE_INDEXES:
        name = f"ix_{table}_{'_'.join(columns)}"
        if name not in {item["name"] for item in sa.inspect(connection).get_indexes(table)}:
            op.create_index(op.f(name), table, list(columns))

    try:
        actual = scope_contract(connection)
    except (KeyError, StopIteration) as exc:
        raise RuntimeError("N9 P1 policy schema drift; refuse to advance migration") from exc
    if actual != _REQUIRED_SCHEMA:
        raise RuntimeError("N9 P1 policy schema drift; refuse to advance migration")


def downgrade() -> None:
    connection = op.get_bind()
    existing = set(sa.inspect(connection).get_table_names())
    if _POLICY in existing:
        connection.exec_driver_sql(f"LOCK TABLE {_POLICY} IN ACCESS EXCLUSIVE MODE")
        if connection.scalar(sa.text(f"SELECT EXISTS (SELECT 1 FROM {_POLICY} WHERE mode='MANAGED')")):
            raise RuntimeError("Managed policy exists; retain its scopes and caps")
    for table in (_OVERRIDE, _SCOPE):
        if table in existing:
            connection.exec_driver_sql(f"LOCK TABLE {table} IN ACCESS EXCLUSIVE MODE")
            if connection.scalar(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")):
                raise RuntimeError("Configured scope or caps exist; retain the P1 schema")
    if _ASSIGNMENT in existing:
        connection.exec_driver_sql(f"LOCK TABLE {_ASSIGNMENT} IN ACCESS EXCLUSIVE MODE")
        columns = {col["name"] for col in sa.inspect(connection).get_columns(_ASSIGNMENT)}
        if "scope_mode" in columns:
            if connection.scalar(
                sa.text(f"SELECT EXISTS (SELECT 1 FROM {_ASSIGNMENT} WHERE scope_mode <> 'NATIVE_ACCESSIBLE')")
            ):
                raise RuntimeError("Configured assignment scope exists; retain the P1 schema")
            op.drop_column(_ASSIGNMENT, "scope_mode")
    for table in (_OVERRIDE, _SCOPE):
        if table in existing:
            op.drop_table(table)
