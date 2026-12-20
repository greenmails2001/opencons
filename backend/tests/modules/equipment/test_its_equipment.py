from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.modules.equipment.schemas import EquipmentCreate, EquipmentResponse, EquipmentUpdate, ITSEquipmentFields
from app.modules.equipment.service import EquipmentService
from tests._pg import transactional_session


def test_its_profile_validates_network_and_coordinates() -> None:
    profile = ITSEquipmentFields(kind="camera_anpr", mac_address="00-11-22-aa-bb-cc", ip_address="2001:0db8::1")
    assert profile.mac_address == "00:11:22:aa:bb:cc"
    assert profile.ip_address == "2001:db8::1"
    with pytest.raises(ValidationError):
        ITSEquipmentFields(kind="camera_anpr", ip_address="192.0.2.1/24")
    with pytest.raises(ValidationError):
        ITSEquipmentFields(kind="camera_anpr", latitude=10)


@pytest.mark.asyncio
async def test_its_profile_round_trip_conflict_expiry_and_removal() -> None:
    today = datetime.now(UTC).date()
    async with transactional_session() as session:
        service = EquipmentService(session)
        unit = await service.create_equipment(
            EquipmentCreate(
                name="ITS camera",
                code=f"ITS-{uuid.uuid4().hex[:8]}",
                serial="CAM-SN",
                its=ITSEquipmentFields(
                    kind="camera_anpr",
                    mac_address="00-11-22-aa-bb-ad",
                    ip_address="192.0.2.7",
                    co_reference="CO-123",
                    cq_reference="CQ-123",
                    calibration_expires_on=today + timedelta(days=8),
                    station_chainage_m="12345.678",
                    latitude="10.1234567",
                    longitude="106.1234567",
                ),
            )
        )
        await session.refresh(unit, attribute_names=["its"])
        out = EquipmentResponse.model_validate(unit)
        assert out.serial == "CAM-SN"
        assert out.its is not None
        assert out.its.ip_address == "192.0.2.7"
        assert out.its.station_chainage_m == Decimal("12345.678")
        assert out.its.co_reference == "CO-123"
        assert out.its.cq_reference == "CQ-123"
        assert out.its.calibration_status == "due_soon"

        with pytest.raises(HTTPException) as error:
            await service.create_equipment(
                EquipmentCreate(
                    name="Duplicate MAC",
                    code=f"ITS-{uuid.uuid4().hex[:8]}",
                    its=ITSEquipmentFields(kind="plc_cabinet", mac_address="00:11:22:aa:bb:ad"),
                )
            )
        assert error.value.status_code == 409

        matches, _ = await service.equipment_repo.list_(search="12345.678", calibration_status="due_soon")
        assert unit.id in {item.id for item in matches}

        await service.update_equipment(unit.id, EquipmentUpdate(its=None))
        assert EquipmentResponse.model_validate(unit).its is None


@pytest.mark.asyncio
async def test_its_migration_enforces_fk_and_paired_gps() -> None:
    migration_path = Path(__file__).resolve().parents[3] / "alembic/versions/vits01_equipment_identity.py"
    spec = spec_from_file_location("vits01_equipment_identity", migration_path)
    assert spec is not None and spec.loader is not None
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)
    async with transactional_session() as session:
        conn = await session.connection()

        def upgrade(sync_connection) -> None:
            with Operations.context(MigrationContext.configure(sync_connection)):
                migration.downgrade()
                migration.upgrade()
                migration.upgrade()
            db = inspect(sync_connection)
            assert "oe_equipment_its" in db.get_table_names()
            assert "ix_oe_equipment_its_calibration_expires_on" in {
                index["name"] for index in db.get_indexes("oe_equipment_its")
            }

        await conn.run_sync(upgrade)
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(
                    text("INSERT INTO oe_equipment_its (id, equipment_id, kind) VALUES (:id, :equipment_id, 'other')"),
                    {"id": str(uuid.uuid4()), "equipment_id": str(uuid.uuid4())},
                )
        unit = await EquipmentService(session).create_equipment(
            EquipmentCreate(code=f"ITS-{uuid.uuid4().hex[:8]}", name="ITS tester")
        )
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(
                    text(
                        "INSERT INTO oe_equipment_its (id, equipment_id, kind, latitude) "
                        "VALUES (:id, :equipment_id, 'other', 10)"
                    ),
                    {"id": str(uuid.uuid4()), "equipment_id": str(unit.id)},
                )
