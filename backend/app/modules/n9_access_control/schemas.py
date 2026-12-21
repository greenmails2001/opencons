"""Strict additive DTOs for the disabled policy control plane."""

from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from app.core.i18n import get_locale
from app.modules.n9_access_control.messages import translate

Name = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=255)]
PermissionKey = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=255)]
ModuleKey = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=100)]
BaseRole = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=16)]
Revision = Annotated[int, Field(strict=True, gt=0)]


class ModuleCap(StrEnum):
    NONE = "NONE"
    VIEW = "VIEW"
    EDIT = "EDIT"
    FULL = "FULL"


class PolicyDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UserModeUpdate(PolicyDTO):
    mode: Literal["LEGACY", "MANAGED"]
    expected_revision: Annotated[int, Field(strict=True, ge=0)]


class UserModeView(PolicyDTO):
    id: UUID
    user_id: UUID
    mode: Literal["LEGACY", "MANAGED"]
    revision: Revision


class UserModeStatus(PolicyDTO):
    user_id: UUID
    mode: Literal["LEGACY", "MANAGED", "NATIVE_ADMIN"]
    pilot_scope: Literal["project-read", "projects-boq"] | None = None
    revision: Annotated[int, Field(strict=True, ge=0)]


class RegistryCheckpointApproval(PolicyDTO):
    expected_revision: Annotated[int, Field(strict=True, ge=0)]
    fingerprint: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    native_marker: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class ProfileCreate(PolicyDTO):
    name: Name
    base_role: BaseRole
    permissions: list[PermissionKey] = Field(default_factory=list, max_length=4096)
    modules: dict[ModuleKey, ModuleCap] = Field(default_factory=dict, max_length=512)

    @field_validator("modules", mode="before")
    @classmethod
    def normalize_caps(cls, value):
        if isinstance(value, dict):
            return {key: cap.upper() if isinstance(cap, str) else cap for key, cap in value.items()}
        return value


class ProfileUpdate(PolicyDTO):
    expected_revision: Revision
    name: Name | None = None
    base_role: BaseRole | None = None
    permissions: list[PermissionKey] | None = Field(default=None, max_length=4096)
    modules: dict[ModuleKey, ModuleCap] | None = Field(default=None, max_length=512)
    active: Annotated[bool, Field(strict=True)] | None = None

    _normalize_caps = field_validator("modules", mode="before")(ProfileCreate.normalize_caps.__func__)

    @model_validator(mode="after")
    def reject_explicit_nulls(self):
        if any(getattr(self, key) is None for key in self.model_fields_set - {"expected_revision"}):
            raise ValueError(translate("errors.profile_change_null", locale=get_locale()))
        return self


class ProfileClone(PolicyDTO):
    expected_revision: Revision
    name: Name


class RevisionRequest(PolicyDTO):
    expected_revision: Revision


class ProfileView(PolicyDTO):
    id: UUID
    name: str
    base_role: str
    active: bool
    revision: int
    created_by: UUID
    updated_by: UUID
    permissions: list[str]
    modules: dict[str, ModuleCap]


class ProfileList(PolicyDTO):
    items: list[ProfileView]
    total: int


class GroupScopeMode(StrEnum):
    PROJECT_SET = "PROJECT_SET"
    NATIVE_ACCESSIBLE = "NATIVE_ACCESSIBLE"


class ScopeSelection(PolicyDTO):
    scope_mode: GroupScopeMode
    project_ids: list[UUID] = Field(default_factory=list, max_length=4096)
    assignment_profile_id: UUID | None = None

    @model_validator(mode="after")
    def check_explicit_scope(self):
        if self.scope_mode == GroupScopeMode.NATIVE_ACCESSIBLE and self.project_ids:
            raise ValueError("Project identifiers require PROJECT_SET")
        if len(set(self.project_ids)) != len(self.project_ids):
            raise ValueError("Duplicate project identifiers")
        return self


class GroupScopeReplace(ScopeSelection):
    expected_revision: Revision


class GroupCapSelection(PolicyDTO):
    modules: dict[ModuleKey, ModuleCap] = Field(default_factory=dict, max_length=512)
    denied_keys: list[PermissionKey] = Field(default_factory=list, max_length=4096)


class GroupCapsReplace(GroupCapSelection):
    expected_revision: Revision


class GroupScopeView(PolicyDTO):
    group_id: UUID
    revision: Revision
    scopes: list[ScopeSelection]


class GroupCapsView(GroupCapSelection):
    group_id: UUID
    revision: Revision


class GroupCreate(PolicyDTO):
    name: Name
    scope_mode: GroupScopeMode


class GroupUpdate(PolicyDTO):
    expected_revision: Revision
    name: Name | None = None
    active: Annotated[bool, Field(strict=True)] | None = None

    @model_validator(mode="after")
    def reject_explicit_nulls(self):
        if any(getattr(self, key) is None for key in self.model_fields_set - {"expected_revision"}):
            raise ValueError(translate("errors.group_change_null", locale=get_locale()))
        return self


class GroupProfilesReplace(PolicyDTO):
    expected_revision: Revision
    profile_ids: list[UUID] = Field(max_length=4096)


class GroupView(PolicyDTO):
    id: UUID
    name: str
    scope_mode: GroupScopeMode
    active: bool
    revision: int
    profile_ids: list[UUID]


class GroupList(PolicyDTO):
    items: list[GroupView]
    total: int


class GroupMembersReplace(PolicyDTO):
    expected_revision: Revision
    user_ids: list[UUID] = Field(strict=True, max_length=4096)

    @field_validator("user_ids", mode="before")
    @classmethod
    def require_uuid_values(cls, value):
        if isinstance(value, list) and any(not isinstance(item, (str, UUID)) for item in value):
            raise ValueError(translate("errors.members_unavailable", locale=get_locale()))
        return value


class GroupMembersView(PolicyDTO):
    group_id: UUID
    revision: Revision
    user_ids: list[UUID]
