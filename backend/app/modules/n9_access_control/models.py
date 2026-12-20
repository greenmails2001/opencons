"""Additive policy metadata; no enrollment or native role mutation.

The native Base supplies surrogate UUID IDs and timestamps. Composite unique
constraints retain canonical association-key identity and same-installation FKs.
The tenant_id field is the configured installation policy namespace, not an
invented native organization/User tenant attribute. Native business caps remain
separate and mandatory when enforcement is implemented.
"""

from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Table,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import GUID, Base

_UUID_CHECK = (
    "tenant_id ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' "
    "AND tenant_id <> '00000000-0000-0000-0000-000000000000'"
)


class _Namespace:
    """Native GUID representation with additional canonical namespace checks."""

    tenant_id: Mapped[UUID] = mapped_column(GUID(), nullable=False)


class PermissionProfile(_Namespace, Base):
    """Explicit permissions bounded by a canonical viewer/editor/manager role."""

    __tablename__ = "oe_n9_access_profile"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_n9_profile_tenant_id"),
        UniqueConstraint("tenant_id", "name", name="uq_n9_profile_tenant_name"),
        CheckConstraint(_UUID_CHECK, name="ck_n9_profile_namespace"),
        CheckConstraint("base_role IN ('viewer','editor','manager')", name="ck_n9_profile_base_role"),
        CheckConstraint("revision > 0", name="ck_n9_profile_revision"),
        CheckConstraint("length(btrim(name)) > 0", name="ck_n9_profile_name"),
    )

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    base_role: Mapped[str] = mapped_column(String(16), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_by: Mapped[UUID] = mapped_column(
        GUID(), ForeignKey("oe_users_user.id", ondelete="RESTRICT", name="fk_n9_profile_created_by"), nullable=False
    )
    updated_by: Mapped[UUID] = mapped_column(
        GUID(), ForeignKey("oe_users_user.id", ondelete="RESTRICT", name="fk_n9_profile_updated_by"), nullable=False
    )


class ProfilePermission(_Namespace, Base):
    """Selected registered key; eligibility is validated by the native registry service."""

    __tablename__ = "oe_n9_access_profile_permission"
    __table_args__ = (
        UniqueConstraint("tenant_id", "profile_id", "permission_key", name="uq_n9_profile_permission"),
        ForeignKeyConstraint(
            ["tenant_id", "profile_id"],
            ["oe_n9_access_profile.tenant_id", "oe_n9_access_profile.id"],
            ondelete="RESTRICT",
            name="fk_n9_permission_profile",
        ),
        CheckConstraint(_UUID_CHECK, name="ck_n9_permission_namespace"),
        CheckConstraint("length(btrim(permission_key)) > 0", name="ck_n9_permission_key"),
    )

    profile_id: Mapped[UUID] = mapped_column(GUID(), nullable=False)
    permission_key: Mapped[str] = mapped_column(String(255), nullable=False)


class ProfileModule(_Namespace, Base):
    """Explicit module cap that can only restrict the selected API allowlist."""

    __tablename__ = "oe_n9_access_profile_module"
    __table_args__ = (
        UniqueConstraint("tenant_id", "profile_id", "module_key", name="uq_n9_profile_module"),
        ForeignKeyConstraint(
            ["tenant_id", "profile_id"],
            ["oe_n9_access_profile.tenant_id", "oe_n9_access_profile.id"],
            ondelete="RESTRICT",
            name="fk_n9_module_profile",
        ),
        CheckConstraint(_UUID_CHECK, name="ck_n9_module_namespace"),
        CheckConstraint("access_level IN ('NONE','VIEW','EDIT','FULL')", name="ck_n9_module_access_level"),
        CheckConstraint("length(btrim(module_key)) > 0", name="ck_n9_module_key"),
    )

    profile_id: Mapped[UUID] = mapped_column(GUID(), nullable=False)
    module_key: Mapped[str] = mapped_column(String(100), nullable=False)
    access_level: Mapped[str] = mapped_column(String(16), nullable=False)


class UserGroup(_Namespace, Base):
    """Named group requiring an explicit scope mode; PROJECT_SET starts empty."""

    __tablename__ = "oe_n9_access_group"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_n9_group_tenant_id"),
        UniqueConstraint("tenant_id", "name", name="uq_n9_group_tenant_name"),
        CheckConstraint(_UUID_CHECK, name="ck_n9_group_namespace"),
        CheckConstraint("scope_mode IN ('PROJECT_SET','NATIVE_ACCESSIBLE')", name="ck_n9_group_scope_mode"),
        CheckConstraint("revision > 0", name="ck_n9_group_revision"),
        CheckConstraint("length(btrim(name)) > 0", name="ck_n9_group_name"),
    )

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    scope_mode: Mapped[str] = mapped_column(String(20), nullable=False)


class GroupProfile(_Namespace, Base):
    """N:M assignment identity, ready for later per-assignment scope references."""

    __tablename__ = "oe_n9_access_group_profile"
    __table_args__ = (
        UniqueConstraint("tenant_id", "group_id", "profile_id", name="uq_n9_group_profile"),
        ForeignKeyConstraint(
            ["tenant_id", "group_id"],
            ["oe_n9_access_group.tenant_id", "oe_n9_access_group.id"],
            ondelete="RESTRICT",
            name="fk_n9_assignment_group",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "profile_id"],
            ["oe_n9_access_profile.tenant_id", "oe_n9_access_profile.id"],
            ondelete="RESTRICT",
            name="fk_n9_assignment_profile",
        ),
        CheckConstraint(_UUID_CHECK, name="ck_n9_assignment_namespace"),
        CheckConstraint("scope_mode IN ('PROJECT_SET','NATIVE_ACCESSIBLE')", name="ck_n9_assignment_scope_mode"),
        Index("ix_n9_assignment_profile", "tenant_id", "profile_id"),
    )

    group_id: Mapped[UUID] = mapped_column(GUID(), nullable=False)
    profile_id: Mapped[UUID] = mapped_column(GUID(), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    scope_mode: Mapped[str] = mapped_column(
        String(20), nullable=False, default="NATIVE_ACCESSIBLE", server_default="NATIVE_ACCESSIBLE"
    )


class GroupScope(_Namespace, Base):
    """One project in a Group or a single Group-Profile assignment's scope."""

    __tablename__ = "oe_n9_access_group_scope"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "group_id"],
            ["oe_n9_access_group.tenant_id", "oe_n9_access_group.id"],
            ondelete="RESTRICT",
            name="fk_n9_scope_group",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "group_id", "assignment_profile_id"],
            [
                "oe_n9_access_group_profile.tenant_id",
                "oe_n9_access_group_profile.group_id",
                "oe_n9_access_group_profile.profile_id",
            ],
            ondelete="RESTRICT",
            name="fk_n9_scope_assignment",
        ),
        CheckConstraint(_UUID_CHECK, name="ck_n9_scope_namespace"),
        Index(
            "uq_n9_scope_group_project",
            "tenant_id",
            "group_id",
            "project_id",
            unique=True,
            postgresql_where=text("assignment_profile_id IS NULL"),
        ),
        Index(
            "uq_n9_scope_assignment_project",
            "tenant_id",
            "group_id",
            "assignment_profile_id",
            "project_id",
            unique=True,
            postgresql_where=text("assignment_profile_id IS NOT NULL"),
        ),
    )

    group_id: Mapped[UUID] = mapped_column(GUID(), nullable=False)
    assignment_profile_id: Mapped[UUID | None] = mapped_column(GUID(), nullable=True)
    project_id: Mapped[UUID] = mapped_column(
        GUID(), ForeignKey("oe_projects_project.id", ondelete="RESTRICT", name="fk_n9_scope_project"), nullable=False
    )


class GroupOverride(_Namespace, Base):
    """A group can cap a module or deny an individual registered permission."""

    __tablename__ = "oe_n9_access_group_override"
    __table_args__ = (
        UniqueConstraint("tenant_id", "group_id", "kind", "key", name="uq_n9_group_override"),
        ForeignKeyConstraint(
            ["tenant_id", "group_id"],
            ["oe_n9_access_group.tenant_id", "oe_n9_access_group.id"],
            ondelete="RESTRICT",
            name="fk_n9_override_group",
        ),
        CheckConstraint(_UUID_CHECK, name="ck_n9_override_namespace"),
        CheckConstraint("length(btrim(key)) > 0", name="ck_n9_override_key"),
        CheckConstraint(
            "(kind = 'DENY_PERMISSION' AND access_level IS NULL) OR "
            "(kind = 'MODULE_CAP' AND access_level IS NOT NULL AND access_level IN ('NONE','VIEW','EDIT','FULL'))",
            name="ck_n9_override_value",
        ),
    )

    group_id: Mapped[UUID] = mapped_column(GUID(), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    key: Mapped[str] = mapped_column(String(255), nullable=False)
    access_level: Mapped[str | None] = mapped_column(String(16), nullable=True)


class GroupMember(_Namespace, Base):
    """Native user membership; does not carry or change the user's native role."""

    __tablename__ = "oe_n9_access_group_member"
    __table_args__ = (
        UniqueConstraint("tenant_id", "group_id", "user_id", name="uq_n9_group_member"),
        ForeignKeyConstraint(
            ["tenant_id", "group_id"],
            ["oe_n9_access_group.tenant_id", "oe_n9_access_group.id"],
            ondelete="RESTRICT",
            name="fk_n9_member_group",
        ),
        CheckConstraint(_UUID_CHECK, name="ck_n9_member_namespace"),
        Index("ix_n9_member_user", "tenant_id", "user_id"),
    )

    group_id: Mapped[UUID] = mapped_column(GUID(), nullable=False)
    user_id: Mapped[UUID] = mapped_column(
        GUID(), ForeignKey("oe_users_user.id", ondelete="RESTRICT", name="fk_n9_member_user"), nullable=False
    )
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")


class UserPolicy(_Namespace, Base):
    """Explicit independent mode; membership removal must never imply Legacy."""

    __tablename__ = "oe_n9_access_user_policy"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", name="uq_n9_user_policy"),
        CheckConstraint(_UUID_CHECK, name="ck_n9_user_policy_namespace"),
        CheckConstraint("mode IN ('LEGACY','MANAGED')", name="ck_n9_user_policy_mode"),
        CheckConstraint("revision > 0", name="ck_n9_user_policy_revision"),
    )

    user_id: Mapped[UUID] = mapped_column(
        GUID(), ForeignKey("oe_users_user.id", ondelete="RESTRICT", name="fk_n9_user_policy_user"), nullable=False
    )
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")


class PolicyRevision(_Namespace, Base):
    """One transactional policy revision counter per installation namespace."""

    __tablename__ = "oe_n9_access_policy_revision"
    __table_args__ = (
        UniqueConstraint("tenant_id", name="uq_n9_policy_revision"),
        CheckConstraint(_UUID_CHECK, name="ck_n9_policy_revision_namespace"),
        CheckConstraint("revision > 0", name="ck_n9_policy_revision_value"),
    )

    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")


# Installation-wide native registry authority. Native matrix edits invalidate
# this single checkpoint in the same transaction as their primary audit.
registry_state = Table(
    "oe_n9_access_registry_state",
    Base.metadata,
    Column("slot", Integer, primary_key=True, autoincrement=False),
    Column("marker", String(64), nullable=False),
    Column("namespace", GUID(), nullable=True),
    Column("approved_marker", String(64), nullable=True),
    Column("fingerprint", String(64), nullable=True),
    Column("approved_revision", Integer, nullable=True),
    CheckConstraint("slot = 1", name="ck_n9_registry_singleton"),
    CheckConstraint("marker ~ '^[0-9a-f]{64}$'", name="ck_n9_registry_marker"),
    CheckConstraint(
        "(namespace IS NULL AND approved_marker IS NULL AND fingerprint IS NULL AND approved_revision IS NULL)"
        " OR (namespace IS NOT NULL AND approved_marker IS NOT NULL AND fingerprint IS NOT NULL"
        " AND approved_revision IS NOT NULL AND approved_revision > 0"
        " AND approved_marker ~ '^[0-9a-f]{64}$' AND fingerprint ~ '^[0-9a-f]{64}$')",
        name="ck_n9_registry_approval",
    ),
)
