"""Configuration and change records for Schedule EVM."""

import uuid
from datetime import date

from sqlalchemy import JSON, CheckConstraint, Date, ForeignKey, Index, Integer, String, UniqueConstraint, event
from sqlalchemy.orm import Mapped, mapped_column

from app.database import GUID, Base
from app.modules.schedule.evm_config_ddl import install_evm_change_guard


class ProjectEvmConfig(Base):
    __tablename__ = "oe_schedule_evm_config"
    __table_args__ = (
        UniqueConstraint("project_id", name="uq_sched_evm_config_project"),
        CheckConstraint("method IN ('linear', 'milestone', 'zero_hundred')", name="ck_sched_evm_config_method"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("oe_projects_project.id", ondelete="CASCADE"), nullable=False
    )
    method: Mapped[str] = mapped_column(String(16), nullable=False)


class EvmMilestoneTemplate(Base):
    __tablename__ = "oe_schedule_evm_template"
    __table_args__ = (UniqueConstraint("project_id", "name", name="uq_sched_evm_template_name"),)

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("oe_projects_project.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    steps: Mapped[list] = mapped_column(JSON, nullable=False)


class EvmConfigChange(Base):
    __tablename__ = "oe_schedule_evm_change"
    __table_args__ = (
        Index("ix_sched_evm_change_project_date", "project_id", "effective_on", "created_at"),
        UniqueConstraint("undo_of_id", name="uq_sched_evm_change_undo"),
        CheckConstraint("changed_count >= 0", name="ck_sched_evm_change_count"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("oe_projects_project.id", ondelete="CASCADE"), nullable=False
    )
    schedule_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("oe_schedule_schedule.id", ondelete="CASCADE"), nullable=True
    )
    actor_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    effective_on: Mapped[date] = mapped_column(Date, nullable=False)
    undo_of_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("oe_schedule_evm_change.id", ondelete="CASCADE"), nullable=True
    )
    changed_count: Mapped[int] = mapped_column(Integer(), nullable=False)
    # Copy values so corrections preserve the prior configuration and saved audit evidence.
    action: Mapped[dict] = mapped_column(JSON, nullable=False)
    before_state: Mapped[dict] = mapped_column(JSON, nullable=False)
    after_state: Mapped[dict] = mapped_column(JSON, nullable=False)
    prior_rows: Mapped[dict] = mapped_column(JSON, nullable=False)


@event.listens_for(EvmConfigChange.__table__, "after_create")
def _guard_fresh_install(_target, connection, **_kwargs) -> None:
    install_evm_change_guard(connection)
