"""Preview and apply Schedule EVM configuration with native project permissions."""

from uuid import UUID

from fastapi import APIRouter, Depends

from app.dependencies import CurrentUserId, RequirePermission, SessionDep, verify_project_access
from app.modules.schedule.evm_config_schemas import EvmConfigRequest
from app.modules.schedule.evm_config_service import EvmConfigService, _schedule

evm_config_router = APIRouter(tags=["schedule"])


@evm_config_router.get(
    "/schedules/{schedule_id}/evm-config",
    dependencies=[Depends(RequirePermission("schedule.read"))],
)
async def get_evm_config(schedule_id: UUID, session: SessionDep, user_id: CurrentUserId) -> dict:
    schedule = await _schedule(session, schedule_id)
    await verify_project_access(schedule.project_id, user_id, session)
    return await EvmConfigService(session).read(schedule_id)


@evm_config_router.post(
    "/schedules/{schedule_id}/evm-config",
    dependencies=[Depends(RequirePermission("schedule.update"))],
)
async def change_evm_config(
    schedule_id: UUID, data: EvmConfigRequest, session: SessionDep, user_id: CurrentUserId
) -> dict:
    schedule = await _schedule(session, schedule_id)
    await verify_project_access(schedule.project_id, user_id, session)
    return await EvmConfigService(session).execute(schedule_id, user_id, data)
