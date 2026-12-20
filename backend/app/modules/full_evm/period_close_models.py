"""Audited period closes pinned to native Full EVM measurements."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, Numeric, String, Text, event, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import GUID, Base
from app.modules.full_evm.period_close_ddl import install_period_close_guards, remove_period_close_guards

ACTIVE_STATUS = "status IN ('submitted', 'closed')"
LIFECYCLE = """
    (status = 'submitted' AND approved_by IS NULL AND approved_at IS NULL
        AND rejected_by IS NULL AND rejected_at IS NULL AND rejection_reason IS NULL)
    OR (status = 'closed' AND approved_by IS NOT NULL AND approved_by <> requested_by
        AND approved_at IS NOT NULL AND approved_at >= requested_at
        AND rejected_by IS NULL AND rejected_at IS NULL AND rejection_reason IS NULL)
    OR (status = 'rejected' AND rejected_by IS NOT NULL AND rejected_by <> requested_by
        AND rejected_at IS NOT NULL AND rejected_at >= requested_at
        AND rejection_reason IS NOT NULL AND length(trim(rejection_reason)) > 0
        AND approved_by IS NULL AND approved_at IS NULL)
"""
REFERENCE = "length(trim(ac_reference)) > 0"


class EVMPeriodClose(Base):
    """A request and final decision on one project's reporting date."""

    __tablename__ = "oe_full_evm_period_close"
    __table_args__ = (
        Index(
            "uq_full_evm_period_close_active_date",
            "project_id",
            "data_date",
            unique=True,
            postgresql_where=text(ACTIVE_STATUS),
            sqlite_where=text(ACTIVE_STATUS),
        ),
        Index("ix_full_evm_period_close_project_date", "project_id", "data_date", "created_at"),
        Index("ix_full_evm_period_close_baseline", "baseline_id"),
        Index("ix_full_evm_period_close_measure", "measure_id"),
        CheckConstraint(LIFECYCLE, name="ck_full_evm_period_close_lifecycle"),
        CheckConstraint(REFERENCE, name="ck_full_evm_period_close_reference"),
    )

    measure_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("oe_full_evm_measure.id", ondelete="RESTRICT"), nullable=False
    )
    baseline_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("oe_full_evm_baseline.id", ondelete="RESTRICT"), nullable=False
    )
    project_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    data_date: Mapped[date] = mapped_column(Date, nullable=False)
    baseline_name: Mapped[str] = mapped_column(String(255), nullable=False)
    currency: Mapped[str | None] = mapped_column(String(3))
    source: Mapped[str] = mapped_column(String(24), nullable=False)
    ac_reference: Mapped[str] = mapped_column(String(500), nullable=False)
    pv: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    ev: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    ac: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    bac: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    spi: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    cpi: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    requested_by: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(GUID())
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejected_by: Mapped[uuid.UUID | None] = mapped_column(GUID())
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejection_reason: Mapped[str | None] = mapped_column(Text())
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="submitted", server_default="submitted")


@event.listens_for(EVMPeriodClose.__table__, "after_create")
def _guard_fresh_install(_target, connection, **_kwargs) -> None:
    install_period_close_guards(connection)


@event.listens_for(EVMPeriodClose.__table__, "before_drop")
def _drop_guards(_target, connection, **_kwargs) -> None:
    remove_period_close_guards(connection)
