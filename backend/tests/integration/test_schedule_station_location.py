"""Round-trip station location through the WBS create, list and update paths."""

import uuid
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.modules.schedule.router import _activity_to_response
from app.modules.schedule.schemas import ActivityCreate, ActivityUpdate, ScheduleCreate
from app.modules.schedule.service import ScheduleService
from tests._pg import transactional_session


@pytest.mark.asyncio
async def test_schedule_station_and_gps_round_trip() -> None:
    async with transactional_session(disable_fks=True) as session:
        service = ScheduleService(session)
        schedule = await service.create_schedule(ScheduleCreate(project_id=uuid.uuid4(), name="Alignment"))
        schedule_id = schedule.id
        point = {"station_chainage_m": "12350.125", "latitude": "10.7876000", "longitude": "106.7009000"}
        common = {"schedule_id": schedule_id, "start_date": "2026-07-01", "end_date": "2026-07-02"}
        placed = await service.create_activity(ActivityCreate(**common, name="ANPR", **point))
        placed_id = placed.id
        await service.create_activity(ActivityCreate(**common, name="No location"))

        rows, total = await service.list_activities_for_schedule(schedule_id, station_chainage_m=Decimal("12350.125"))
        assert total == 1 and [row.id for row in rows] == [placed_id]
        rendered = _activity_to_response(rows[0]).model_dump(mode="json")
        assert all(rendered[key] == value for key, value in point.items())

        gantt = await service.get_gantt_data(schedule_id)
        gantt_row = next(row for row in gantt.activities if row.id == placed_id)
        assert gantt_row.station_chainage_m == Decimal("12350.125")

        with pytest.raises(ValidationError, match="Supply or clear latitude and longitude together"):
            ActivityUpdate(latitude="0")
        cleared = await service.update_activity(placed_id, ActivityUpdate(latitude=None, longitude=None))
        assert cleared.latitude is None and cleared.longitude is None
