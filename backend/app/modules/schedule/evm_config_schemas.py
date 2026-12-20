"""Schedule EVM configuration API inputs."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.modules.schedule.evm_math import EvmMethod

ActivityType = Literal["task", "milestone", "summary"]
ActionKind = Literal["bulk", "project", "wbs", "rule", "template_save", "template_apply", "undo"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class EvmTemplateStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    weight: Decimal = Field(gt=0, max_digits=10, decimal_places=4)
    offset_days: int = Field(ge=0, le=36525)


class EvmConfigAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: ActionKind
    method: EvmMethod | None = None
    activity_ids: list[UUID] = Field(default_factory=list, max_length=100_000)
    wbs_id: UUID | None = None
    activity_code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)] | None = None
    activity_type: ActivityType | None = None
    code_value_id: UUID | None = None
    work_package_value_id: UUID | None = None
    template_id: UUID | None = None
    template_name: Name | None = None
    steps: list[EvmTemplateStep] = Field(default_factory=list, max_length=50)
    change_id: UUID | None = None

    @model_validator(mode="after")
    def validate_action(self) -> "EvmConfigAction":
        permitted = {
            "bulk": {"activity_ids", "method"},
            "project": {"method"},
            "wbs": {"wbs_id", "method"},
            "rule": {"wbs_id", "activity_code", "activity_type", "code_value_id", "work_package_value_id", "method"},
            "template_save": {"template_name", "steps"},
            "template_apply": {"template_id", "activity_ids"},
            "undo": {"change_id"},
        }
        supplied = self.model_fields_set - {"kind"}
        if supplied - permitted[self.kind]:
            raise ValueError(f"Unexpected fields for {self.kind}: {', '.join(sorted(supplied - permitted[self.kind]))}")
        if self.kind in {"bulk", "template_apply"} and not self.activity_ids:
            raise ValueError("Select at least one activity")
        if self.kind == "project" and self.method is None:
            raise ValueError("Choose a project default method")
        if self.kind == "wbs" and not self.wbs_id:
            raise ValueError("Choose a WBS summary")
        if self.kind == "rule" and not any(
            (self.wbs_id, self.activity_code, self.activity_type, self.code_value_id, self.work_package_value_id)
        ):
            raise ValueError("Add at least one IF condition or use bulk update")
        if self.kind == "template_save":
            if not self.template_name or not self.steps:
                raise ValueError("A template needs a name and at least one weighted milestone")
            if len({step.name.casefold() for step in self.steps}) != len(self.steps):
                raise ValueError("Milestone names must be unique within a template")
        if self.kind == "template_apply" and not self.template_id:
            raise ValueError("Choose a milestone template")
        if self.kind == "undo" and not self.change_id:
            raise ValueError("Choose a change to undo")
        return self


class EvmConfigRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: EvmConfigAction
    as_of_date: date
    preview_token: str | None = Field(default=None, max_length=200)
