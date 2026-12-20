"""Add frozen P0 bounded-profile policy tables without changing native data."""

import sqlalchemy as sa
from alembic import op

revision = "n9ac01_bounded_profiles"
down_revision = "vits04_evm_period_close"
branch_labels = None
depends_on = None

_PROFILE = "oe_n9_access_profile"
_PERMISSION = "oe_n9_access_profile_permission"
_MODULE = "oe_n9_access_profile_module"
_GROUP = "oe_n9_access_group"
_ASSIGNMENT = "oe_n9_access_group_profile"
_MEMBER = "oe_n9_access_group_member"
_USER_POLICY = "oe_n9_access_user_policy"
_REVISION = "oe_n9_access_policy_revision"
_TABLES = (_PROFILE, _PERMISSION, _MODULE, _GROUP, _ASSIGNMENT, _MEMBER, _USER_POLICY, _REVISION)
_NAMESPACE = (
    "tenant_id ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' "
    "AND tenant_id <> '00000000-0000-0000-0000-000000000000'"
)


def _identity(table):
    return (
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
    )


def _check(table, name, expression):
    # Freeze the native naming convention in the historical revision. op.f
    # avoids applying target_metadata's convention a second time in real env.py.
    return sa.CheckConstraint(expression, name=op.f(f"ck_{table}_{name}"))


def _active():
    return sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true())


def _revision():
    return sa.Column("revision", sa.Integer(), nullable=False, server_default="1")


def _profile():
    op.create_table(
        _PROFILE,
        *_identity(_PROFILE),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("base_role", sa.String(16), nullable=False),
        _active(),
        _revision(),
        sa.Column("created_by", sa.String(36), nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=False),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_n9_profile_tenant_id")),
        sa.UniqueConstraint("tenant_id", "name", name=op.f("uq_n9_profile_tenant_name")),
        _check(_PROFILE, "ck_n9_profile_namespace", _NAMESPACE),
        _check(_PROFILE, "ck_n9_profile_base_role", "base_role IN ('viewer','editor','manager')"),
        _check(_PROFILE, "ck_n9_profile_revision", "revision > 0"),
        _check(_PROFILE, "ck_n9_profile_name", "length(btrim(name)) > 0"),
        sa.ForeignKeyConstraint(
            ["created_by"], ["oe_users_user.id"], ondelete="RESTRICT", name=op.f("fk_n9_profile_created_by")
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"], ["oe_users_user.id"], ondelete="RESTRICT", name=op.f("fk_n9_profile_updated_by")
        ),
    )


def _permission():
    op.create_table(
        _PERMISSION,
        *_identity(_PERMISSION),
        sa.Column("profile_id", sa.String(36), nullable=False),
        sa.Column("permission_key", sa.String(255), nullable=False),
        sa.UniqueConstraint("tenant_id", "profile_id", "permission_key", name=op.f("uq_n9_profile_permission")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "profile_id"],
            [f"{_PROFILE}.tenant_id", f"{_PROFILE}.id"],
            ondelete="RESTRICT",
            name=op.f("fk_n9_permission_profile"),
        ),
        _check(_PERMISSION, "ck_n9_permission_namespace", _NAMESPACE),
        _check(_PERMISSION, "ck_n9_permission_key", "length(btrim(permission_key)) > 0"),
    )


def _module():
    op.create_table(
        _MODULE,
        *_identity(_MODULE),
        sa.Column("profile_id", sa.String(36), nullable=False),
        sa.Column("module_key", sa.String(100), nullable=False),
        sa.Column("access_level", sa.String(16), nullable=False),
        sa.UniqueConstraint("tenant_id", "profile_id", "module_key", name=op.f("uq_n9_profile_module")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "profile_id"],
            [f"{_PROFILE}.tenant_id", f"{_PROFILE}.id"],
            ondelete="RESTRICT",
            name=op.f("fk_n9_module_profile"),
        ),
        _check(_MODULE, "ck_n9_module_namespace", _NAMESPACE),
        _check(_MODULE, "ck_n9_module_access_level", "access_level IN ('NONE','VIEW','EDIT','FULL')"),
        _check(_MODULE, "ck_n9_module_key", "length(btrim(module_key)) > 0"),
    )


def _group():
    op.create_table(
        _GROUP,
        *_identity(_GROUP),
        sa.Column("name", sa.String(255), nullable=False),
        _active(),
        _revision(),
        sa.Column("scope_mode", sa.String(20), nullable=False),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_n9_group_tenant_id")),
        sa.UniqueConstraint("tenant_id", "name", name=op.f("uq_n9_group_tenant_name")),
        _check(_GROUP, "ck_n9_group_namespace", _NAMESPACE),
        _check(_GROUP, "ck_n9_group_scope_mode", "scope_mode IN ('PROJECT_SET','NATIVE_ACCESSIBLE')"),
        _check(_GROUP, "ck_n9_group_revision", "revision > 0"),
        _check(_GROUP, "ck_n9_group_name", "length(btrim(name)) > 0"),
    )


def _assignment():
    op.create_table(
        _ASSIGNMENT,
        *_identity(_ASSIGNMENT),
        sa.Column("group_id", sa.String(36), nullable=False),
        sa.Column("profile_id", sa.String(36), nullable=False),
        _active(),
        sa.UniqueConstraint("tenant_id", "group_id", "profile_id", name=op.f("uq_n9_group_profile")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "group_id"],
            [f"{_GROUP}.tenant_id", f"{_GROUP}.id"],
            ondelete="RESTRICT",
            name=op.f("fk_n9_assignment_group"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "profile_id"],
            [f"{_PROFILE}.tenant_id", f"{_PROFILE}.id"],
            ondelete="RESTRICT",
            name=op.f("fk_n9_assignment_profile"),
        ),
        _check(_ASSIGNMENT, "ck_n9_assignment_namespace", _NAMESPACE),
    )


def _member():
    op.create_table(
        _MEMBER,
        *_identity(_MEMBER),
        sa.Column("group_id", sa.String(36), nullable=False),
        sa.Column("user_id", sa.String(36), nullable=False),
        _active(),
        sa.UniqueConstraint("tenant_id", "group_id", "user_id", name=op.f("uq_n9_group_member")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "group_id"],
            [f"{_GROUP}.tenant_id", f"{_GROUP}.id"],
            ondelete="RESTRICT",
            name=op.f("fk_n9_member_group"),
        ),
        sa.ForeignKeyConstraint(["user_id"], ["oe_users_user.id"], ondelete="RESTRICT", name=op.f("fk_n9_member_user")),
        _check(_MEMBER, "ck_n9_member_namespace", _NAMESPACE),
    )


def _user_policy():
    op.create_table(
        _USER_POLICY,
        *_identity(_USER_POLICY),
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        _revision(),
        sa.UniqueConstraint("tenant_id", "user_id", name=op.f("uq_n9_user_policy")),
        sa.ForeignKeyConstraint(
            ["user_id"], ["oe_users_user.id"], ondelete="RESTRICT", name=op.f("fk_n9_user_policy_user")
        ),
        _check(_USER_POLICY, "ck_n9_user_policy_namespace", _NAMESPACE),
        _check(_USER_POLICY, "ck_n9_user_policy_mode", "mode IN ('LEGACY','MANAGED')"),
        _check(_USER_POLICY, "ck_n9_user_policy_revision", "revision > 0"),
    )


def _policy_revision():
    op.create_table(
        _REVISION,
        *_identity(_REVISION),
        _revision(),
        sa.UniqueConstraint("tenant_id", name=op.f("uq_n9_policy_revision")),
        _check(_REVISION, "ck_n9_policy_revision_namespace", _NAMESPACE),
        _check(_REVISION, "ck_n9_policy_revision_value", "revision > 0"),
    )


_CREATE = (_profile, _permission, _module, _group, _assignment, _member, _user_policy, _policy_revision)
# Include the native metadata after_create FK performance indexes as frozen DDL,
# so both install paths have the same reflected indexes, not just ORM declarations.
_INDEXES = (
    ("ix_oe_n9_access_profile_created_by", _PROFILE, ["created_by"]),
    ("ix_oe_n9_access_profile_updated_by", _PROFILE, ["updated_by"]),
    ("ix_oe_n9_access_profile_permission_profile_id", _PERMISSION, ["profile_id"]),
    ("ix_oe_n9_access_profile_module_profile_id", _MODULE, ["profile_id"]),
    ("ix_n9_assignment_profile", _ASSIGNMENT, ["tenant_id", "profile_id"]),
    ("ix_oe_n9_access_group_profile_group_id", _ASSIGNMENT, ["group_id"]),
    ("ix_oe_n9_access_group_profile_profile_id", _ASSIGNMENT, ["profile_id"]),
    ("ix_n9_member_user", _MEMBER, ["tenant_id", "user_id"]),
    ("ix_oe_n9_access_group_member_group_id", _MEMBER, ["group_id"]),
    ("ix_oe_n9_access_group_member_user_id", _MEMBER, ["user_id"]),
    ("ix_oe_n9_access_user_policy_user_id", _USER_POLICY, ["user_id"]),
)


# Frozen PostgreSQL 16 catalog invariants for this historical P0 revision.
# Extra later columns/constraints/indexes are allowed; required invariants cannot
# disappear or change while an existing database is stamped as upgraded.
_REQUIRED_SCHEMA = {
    "oe_n9_access_group": {
        "checks": {
            "ck_oe_n9_access_group_ck_n9_group_name": "length(btrim(name::text))>0",
            "ck_oe_n9_access_group_ck_n9_group_namespace": "tenant_id::text~'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'::textANDtenant_id::text<>'00000000-0000-0000-0000-000000000000'::text",
            "ck_oe_n9_access_group_ck_n9_group_revision": "revision>0",
            "ck_oe_n9_access_group_ck_n9_group_scope_mode": "scope_mode::text=ANY(ARRAY['PROJECT_SET'::charactervarying,'NATIVE_ACCESSIBLE'::charactervarying]::text[])",
        },
        "columns": {
            "active": ("BOOLEAN", False, "true"),
            "created_at": ("TIMESTAMP", False, "now()"),
            "id": ("VARCHAR(36)", False, None),
            "name": ("VARCHAR(255)", False, None),
            "revision": ("INTEGER", False, "1"),
            "scope_mode": ("VARCHAR(20)", False, None),
            "tenant_id": ("VARCHAR(36)", False, None),
            "updated_at": ("TIMESTAMP", False, "now()"),
        },
        "fks": {},
        "indexes": {
            "uq_n9_group_tenant_id": (("tenant_id", "id"), True),
            "uq_n9_group_tenant_name": (("tenant_id", "name"), True),
        },
        "pk": ("pk_oe_n9_access_group", ("id",)),
        "unique": {"uq_n9_group_tenant_id": ("tenant_id", "id"), "uq_n9_group_tenant_name": ("tenant_id", "name")},
    },
    "oe_n9_access_group_member": {
        "checks": {
            "ck_oe_n9_access_group_member_ck_n9_member_namespace": "tenant_id::text~'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'::textANDtenant_id::text<>'00000000-0000-0000-0000-000000000000'::text"
        },
        "columns": {
            "active": ("BOOLEAN", False, "true"),
            "created_at": ("TIMESTAMP", False, "now()"),
            "group_id": ("VARCHAR(36)", False, None),
            "id": ("VARCHAR(36)", False, None),
            "tenant_id": ("VARCHAR(36)", False, None),
            "updated_at": ("TIMESTAMP", False, "now()"),
            "user_id": ("VARCHAR(36)", False, None),
        },
        "fks": {
            "fk_n9_member_group": (("tenant_id", "group_id"), "oe_n9_access_group", ("tenant_id", "id"), "RESTRICT"),
            "fk_n9_member_user": (("user_id",), "oe_users_user", ("id",), "RESTRICT"),
        },
        "indexes": {
            "ix_n9_member_user": (("tenant_id", "user_id"), False),
            "ix_oe_n9_access_group_member_group_id": (("group_id",), False),
            "ix_oe_n9_access_group_member_user_id": (("user_id",), False),
            "uq_n9_group_member": (("tenant_id", "group_id", "user_id"), True),
        },
        "pk": ("pk_oe_n9_access_group_member", ("id",)),
        "unique": {"uq_n9_group_member": ("tenant_id", "group_id", "user_id")},
    },
    "oe_n9_access_group_profile": {
        "checks": {
            "ck_oe_n9_access_group_profile_ck_n9_assignment_namespace": "tenant_id::text~'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'::textANDtenant_id::text<>'00000000-0000-0000-0000-000000000000'::text"
        },
        "columns": {
            "active": ("BOOLEAN", False, "true"),
            "created_at": ("TIMESTAMP", False, "now()"),
            "group_id": ("VARCHAR(36)", False, None),
            "id": ("VARCHAR(36)", False, None),
            "profile_id": ("VARCHAR(36)", False, None),
            "tenant_id": ("VARCHAR(36)", False, None),
            "updated_at": ("TIMESTAMP", False, "now()"),
        },
        "fks": {
            "fk_n9_assignment_group": (
                ("tenant_id", "group_id"),
                "oe_n9_access_group",
                ("tenant_id", "id"),
                "RESTRICT",
            ),
            "fk_n9_assignment_profile": (
                ("tenant_id", "profile_id"),
                "oe_n9_access_profile",
                ("tenant_id", "id"),
                "RESTRICT",
            ),
        },
        "indexes": {
            "ix_n9_assignment_profile": (("tenant_id", "profile_id"), False),
            "ix_oe_n9_access_group_profile_group_id": (("group_id",), False),
            "ix_oe_n9_access_group_profile_profile_id": (("profile_id",), False),
            "uq_n9_group_profile": (("tenant_id", "group_id", "profile_id"), True),
        },
        "pk": ("pk_oe_n9_access_group_profile", ("id",)),
        "unique": {"uq_n9_group_profile": ("tenant_id", "group_id", "profile_id")},
    },
    "oe_n9_access_policy_revision": {
        "checks": {
            "ck_oe_n9_access_policy_revision_ck_n9_policy_revision_namespace": "tenant_id::text~'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'::textANDtenant_id::text<>'00000000-0000-0000-0000-000000000000'::text",
            "ck_oe_n9_access_policy_revision_ck_n9_policy_revision_value": "revision>0",
        },
        "columns": {
            "created_at": ("TIMESTAMP", False, "now()"),
            "id": ("VARCHAR(36)", False, None),
            "revision": ("INTEGER", False, "1"),
            "tenant_id": ("VARCHAR(36)", False, None),
            "updated_at": ("TIMESTAMP", False, "now()"),
        },
        "fks": {},
        "indexes": {"uq_n9_policy_revision": (("tenant_id",), True)},
        "pk": ("pk_oe_n9_access_policy_revision", ("id",)),
        "unique": {"uq_n9_policy_revision": ("tenant_id",)},
    },
    "oe_n9_access_profile": {
        "checks": {
            "ck_oe_n9_access_profile_ck_n9_profile_base_role": "base_role::text=ANY(ARRAY['viewer'::charactervarying,'editor'::charactervarying,'manager'::charactervarying]::text[])",
            "ck_oe_n9_access_profile_ck_n9_profile_name": "length(btrim(name::text))>0",
            "ck_oe_n9_access_profile_ck_n9_profile_namespace": "tenant_id::text~'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'::textANDtenant_id::text<>'00000000-0000-0000-0000-000000000000'::text",
            "ck_oe_n9_access_profile_ck_n9_profile_revision": "revision>0",
        },
        "columns": {
            "active": ("BOOLEAN", False, "true"),
            "base_role": ("VARCHAR(16)", False, None),
            "created_at": ("TIMESTAMP", False, "now()"),
            "created_by": ("VARCHAR(36)", False, None),
            "id": ("VARCHAR(36)", False, None),
            "name": ("VARCHAR(255)", False, None),
            "revision": ("INTEGER", False, "1"),
            "tenant_id": ("VARCHAR(36)", False, None),
            "updated_at": ("TIMESTAMP", False, "now()"),
            "updated_by": ("VARCHAR(36)", False, None),
        },
        "fks": {
            "fk_n9_profile_created_by": (("created_by",), "oe_users_user", ("id",), "RESTRICT"),
            "fk_n9_profile_updated_by": (("updated_by",), "oe_users_user", ("id",), "RESTRICT"),
        },
        "indexes": {
            "ix_oe_n9_access_profile_created_by": (("created_by",), False),
            "ix_oe_n9_access_profile_updated_by": (("updated_by",), False),
            "uq_n9_profile_tenant_id": (("tenant_id", "id"), True),
            "uq_n9_profile_tenant_name": (("tenant_id", "name"), True),
        },
        "pk": ("pk_oe_n9_access_profile", ("id",)),
        "unique": {"uq_n9_profile_tenant_id": ("tenant_id", "id"), "uq_n9_profile_tenant_name": ("tenant_id", "name")},
    },
    "oe_n9_access_profile_module": {
        "checks": {
            "ck_oe_n9_access_profile_module_ck_n9_module_access_level": "access_level::text=ANY(ARRAY['NONE'::charactervarying,'VIEW'::charactervarying,'EDIT'::charactervarying,'FULL'::charactervarying]::text[])",
            "ck_oe_n9_access_profile_module_ck_n9_module_key": "length(btrim(module_key::text))>0",
            "ck_oe_n9_access_profile_module_ck_n9_module_namespace": "tenant_id::text~'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'::textANDtenant_id::text<>'00000000-0000-0000-0000-000000000000'::text",
        },
        "columns": {
            "access_level": ("VARCHAR(16)", False, None),
            "created_at": ("TIMESTAMP", False, "now()"),
            "id": ("VARCHAR(36)", False, None),
            "module_key": ("VARCHAR(100)", False, None),
            "profile_id": ("VARCHAR(36)", False, None),
            "tenant_id": ("VARCHAR(36)", False, None),
            "updated_at": ("TIMESTAMP", False, "now()"),
        },
        "fks": {
            "fk_n9_module_profile": (
                ("tenant_id", "profile_id"),
                "oe_n9_access_profile",
                ("tenant_id", "id"),
                "RESTRICT",
            )
        },
        "indexes": {
            "ix_oe_n9_access_profile_module_profile_id": (("profile_id",), False),
            "uq_n9_profile_module": (("tenant_id", "profile_id", "module_key"), True),
        },
        "pk": ("pk_oe_n9_access_profile_module", ("id",)),
        "unique": {"uq_n9_profile_module": ("tenant_id", "profile_id", "module_key")},
    },
    "oe_n9_access_profile_permission": {
        "checks": {
            "ck_oe_n9_access_profile_permission_ck_n9_permission_key": "length(btrim(permission_key::text))>0",
            "ck_oe_n9_access_profile_permission_ck_n9_permission_namespace": "tenant_id::text~'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'::textANDtenant_id::text<>'00000000-0000-0000-0000-000000000000'::text",
        },
        "columns": {
            "created_at": ("TIMESTAMP", False, "now()"),
            "id": ("VARCHAR(36)", False, None),
            "permission_key": ("VARCHAR(255)", False, None),
            "profile_id": ("VARCHAR(36)", False, None),
            "tenant_id": ("VARCHAR(36)", False, None),
            "updated_at": ("TIMESTAMP", False, "now()"),
        },
        "fks": {
            "fk_n9_permission_profile": (
                ("tenant_id", "profile_id"),
                "oe_n9_access_profile",
                ("tenant_id", "id"),
                "RESTRICT",
            )
        },
        "indexes": {
            "ix_oe_n9_access_profile_permission_profile_id": (("profile_id",), False),
            "uq_n9_profile_permission": (("tenant_id", "profile_id", "permission_key"), True),
        },
        "pk": ("pk_oe_n9_access_profile_permission", ("id",)),
        "unique": {"uq_n9_profile_permission": ("tenant_id", "profile_id", "permission_key")},
    },
    "oe_n9_access_user_policy": {
        "checks": {
            "ck_oe_n9_access_user_policy_ck_n9_user_policy_mode": "mode::text=ANY(ARRAY['LEGACY'::charactervarying,'MANAGED'::charactervarying]::text[])",
            "ck_oe_n9_access_user_policy_ck_n9_user_policy_namespace": "tenant_id::text~'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'::textANDtenant_id::text<>'00000000-0000-0000-0000-000000000000'::text",
            "ck_oe_n9_access_user_policy_ck_n9_user_policy_revision": "revision>0",
        },
        "columns": {
            "created_at": ("TIMESTAMP", False, "now()"),
            "id": ("VARCHAR(36)", False, None),
            "mode": ("VARCHAR(16)", False, None),
            "revision": ("INTEGER", False, "1"),
            "tenant_id": ("VARCHAR(36)", False, None),
            "updated_at": ("TIMESTAMP", False, "now()"),
            "user_id": ("VARCHAR(36)", False, None),
        },
        "fks": {"fk_n9_user_policy_user": (("user_id",), "oe_users_user", ("id",), "RESTRICT")},
        "indexes": {
            "ix_oe_n9_access_user_policy_user_id": (("user_id",), False),
            "uq_n9_user_policy": (("tenant_id", "user_id"), True),
        },
        "pk": ("pk_oe_n9_access_user_policy", ("id",)),
        "unique": {"uq_n9_user_policy": ("tenant_id", "user_id")},
    },
}


def _verify_existing_schema(connection, tables) -> None:
    inspector = sa.inspect(connection)
    for table in tables:
        required = _REQUIRED_SCHEMA[table]
        actual = {
            "columns": {
                c["name"]: (str(c["type"]), c["nullable"], c.get("default")) for c in inspector.get_columns(table)
            },
            "checks": {c["name"]: "".join(c["sqltext"].split()) for c in inspector.get_check_constraints(table)},
            "unique": {c["name"]: tuple(c["column_names"]) for c in inspector.get_unique_constraints(table)},
            "fks": {
                c["name"]: (
                    tuple(c["constrained_columns"]),
                    c["referred_table"],
                    tuple(c["referred_columns"]),
                    c["options"].get("ondelete"),
                )
                for c in inspector.get_foreign_keys(table)
            },
            "indexes": {c["name"]: (tuple(c["column_names"]), c["unique"]) for c in inspector.get_indexes(table)},
        }
        primary = inspector.get_pk_constraint(table)
        if (primary["name"], tuple(primary["constrained_columns"])) != required["pk"]:
            raise RuntimeError("N9 policy schema drift; refuse to advance migration")
        for kind, values in actual.items():
            if any(values.get(name) != expected for name, expected in required[kind].items()):
                raise RuntimeError("N9 policy schema drift; refuse to advance migration")


def upgrade() -> None:
    connection = op.get_bind()
    existing = set(sa.inspect(connection).get_table_names())
    _verify_existing_schema(connection, existing.intersection(_TABLES))
    for table, create in zip(_TABLES, _CREATE, strict=True):
        if table not in existing:
            create()
    for name, table, columns in _INDEXES:
        if name not in {i["name"] for i in sa.inspect(connection).get_indexes(table)}:
            op.create_index(op.f(name), table, columns)
    _verify_existing_schema(connection, _TABLES)


def downgrade() -> None:
    connection = op.get_bind()
    existing = set(sa.inspect(connection).get_table_names())
    if _USER_POLICY in existing:
        connection.exec_driver_sql(f"LOCK TABLE {_USER_POLICY} IN ACCESS EXCLUSIVE MODE")
        managed = connection.scalar(sa.text(f"SELECT EXISTS (SELECT 1 FROM {_USER_POLICY} WHERE mode = 'MANAGED')"))
        if managed:
            raise RuntimeError("Managed policy exists; retain authorization tables and deny-safe traffic handling")
    for table in reversed(_TABLES):
        if table in existing:
            op.drop_table(table)
