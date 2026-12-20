"""API contracts for submitted and closed Full EVM periods."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class PeriodCloseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    measure_id: UUID
    ac_reference: str = Field(min_length=1, max_length=500)


class PeriodCloseReject(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reason: str = Field(min_length=1, max_length=1000)


class PeriodCloseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    baseline_id: UUID
    baseline_name: str
    measure_id: UUID
    project_id: UUID
    data_date: date
    currency: str | None
    source: str
    ac_reference: str
    status: Literal["submitted", "closed", "rejected"]
    pv: Decimal
    ev: Decimal
    ac: Decimal
    bac: Decimal
    spi: Decimal | None
    cpi: Decimal | None
    requested_by: UUID
    requested_at: datetime
    approved_by: UUID | None
    approved_at: datetime | None
    rejected_by: UUID | None
    rejected_at: datetime | None
    rejection_reason: str | None


class PeriodCloseListResponse(BaseModel):
    items: list[PeriodCloseResponse]
    total: int
