"""Native-module policy management routes with opt-in pilot enrollment."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import CurrentUserPayload, RequireRole, SessionDep
from app.modules.n9_access_control import (
    explanation,
    group_service,
    membership_service,
    mode_service,
    profile_service,
    registry_checkpoint,
)
from app.modules.n9_access_control.mutation import POLICY_REVISION_HEADER, pending_policy_revision
from app.modules.n9_access_control.pilot import available_pilot_scope, pilot_is_bound
from app.modules.n9_access_control.policy_audit import GroupSnapshot, PolicyAuditEvent, get_policy_history
from app.modules.n9_access_control.schemas import (
    GroupCapsReplace,
    GroupCapsView,
    GroupCreate,
    GroupList,
    GroupMembersReplace,
    GroupMembersView,
    GroupProfilesReplace,
    GroupScopeReplace,
    GroupScopeView,
    GroupUpdate,
    GroupView,
    ProfileClone,
    ProfileCreate,
    ProfileList,
    ProfileUpdate,
    ProfileView,
    RegistryCheckpointApproval,
    RevisionRequest,
    UserModeUpdate,
    UserModeStatus,
    UserModeView,
)

router = APIRouter(dependencies=[Depends(RequireRole("admin"))])


@router.get("/registry-checkpoint/")
async def get_registry_checkpoint(session: SessionDep, payload: CurrentUserPayload):
    return await registry_checkpoint.checkpoint_status(session, payload["sub"])


@router.put("/registry-checkpoint/")
async def approve_registry_checkpoint(
    data: RegistryCheckpointApproval, session: SessionDep, payload: CurrentUserPayload
):
    return await registry_checkpoint.approve_checkpoint(
        session,
        actor_id=payload["sub"],
        expected_revision=data.expected_revision,
        fingerprint=data.fingerprint,
        marker=data.native_marker,
    )


def _mutation_response[PolicyResult](response: Response, session: AsyncSession, result: PolicyResult) -> PolicyResult:
    response.headers[POLICY_REVISION_HEADER] = str(pending_policy_revision(session))
    return result


@router.put("/users/{user_id}/mode/", response_model=UserModeView)
async def update_user_mode(
    user_id: UUID,
    data: UserModeUpdate,
    response: Response,
    session: SessionDep,
    payload: CurrentUserPayload,
    request: Request,
):
    result = await mode_service.update_user_mode(
        session,
        actor_id=payload["sub"],
        user_id=user_id,
        data=data,
        pilot_ready=pilot_is_bound(request.app),
    )
    return _mutation_response(response, session, result)


@router.get("/users/{user_id}/mode/", response_model=UserModeStatus)
async def get_user_mode(
    user_id: UUID, request: Request, response: Response, session: SessionDep, payload: CurrentUserPayload
):
    response.headers["Cache-Control"] = "no-store"
    return await mode_service.get_user_mode(
        session, actor_id=payload["sub"], user_id=user_id,
        pilot_scope=available_pilot_scope(request.app, user_id),
    )


@router.get("/users/{user_id}/projects/{project_id}/access-preview/")
async def preview_project_access(
    user_id: UUID, project_id: UUID, response: Response, session: SessionDep, payload: CurrentUserPayload
):
    response.headers["Cache-Control"] = "no-store"
    return await explanation.explain_project(session, actor_id=payload["sub"], user_id=user_id, project_id=project_id)


@router.get("/history/{event_id}/", response_model=PolicyAuditEvent)
async def read_policy_history(event_id: UUID, response: Response, session: SessionDep, payload: CurrentUserPayload):
    event = await get_policy_history(session, actor_id=payload["sub"], event_id=event_id)
    response.headers["Cache-Control"] = "no-store"
    return event


@router.get("/catalog/")
async def catalog(session: SessionDep, payload: CurrentUserPayload):
    return await profile_service.catalog(session, actor_id=payload["sub"])


@router.post("/profiles/", response_model=ProfileView, status_code=201)
async def create_profile(data: ProfileCreate, response: Response, session: SessionDep, payload: CurrentUserPayload):
    result = await profile_service.create_profile(session, actor_id=payload["sub"], data=data)
    return _mutation_response(response, session, result)


@router.get("/profiles/", response_model=ProfileList)
async def list_profiles(session: SessionDep, payload: CurrentUserPayload):
    return await profile_service.list_profiles(session, actor_id=payload["sub"])


@router.get("/profiles/{profile_id}/", response_model=ProfileView)
async def get_profile(profile_id: UUID, session: SessionDep, payload: CurrentUserPayload):
    return await profile_service.get_profile(session, actor_id=payload["sub"], profile_id=profile_id)


@router.patch("/profiles/{profile_id}/", response_model=ProfileView)
async def update_profile(
    profile_id: UUID, data: ProfileUpdate, response: Response, session: SessionDep, payload: CurrentUserPayload
):
    result = await profile_service.update_profile(session, actor_id=payload["sub"], profile_id=profile_id, data=data)
    return _mutation_response(response, session, result)


@router.post("/profiles/{profile_id}/clone/", response_model=ProfileView, status_code=201)
async def clone_profile(
    profile_id: UUID, data: ProfileClone, response: Response, session: SessionDep, payload: CurrentUserPayload
):
    result = await profile_service.clone_profile(session, actor_id=payload["sub"], profile_id=profile_id, data=data)
    return _mutation_response(response, session, result)


@router.post("/profiles/{profile_id}/deactivate/", response_model=ProfileView)
async def deactivate_profile(
    profile_id: UUID, data: RevisionRequest, response: Response, session: SessionDep, payload: CurrentUserPayload
):
    result = await profile_service.deactivate_profile(
        session, actor_id=payload["sub"], profile_id=profile_id, expected_revision=data.expected_revision
    )
    return _mutation_response(response, session, result)


@router.post("/groups/", response_model=GroupView, status_code=201)
async def create_group(data: GroupCreate, response: Response, session: SessionDep, payload: CurrentUserPayload):
    result = await group_service.create_group(session, actor_id=payload["sub"], data=data)
    return _mutation_response(response, session, result)


@router.get("/groups/", response_model=GroupList)
async def list_groups(session: SessionDep, payload: CurrentUserPayload):
    return await group_service.list_groups(session, actor_id=payload["sub"])


@router.get("/groups/{group_id}/", response_model=GroupView)
async def get_group(group_id: UUID, session: SessionDep, payload: CurrentUserPayload):
    return await group_service.get_group(session, actor_id=payload["sub"], group_id=group_id)


@router.patch("/groups/{group_id}/", response_model=GroupView)
async def update_group(
    group_id: UUID, data: GroupUpdate, response: Response, session: SessionDep, payload: CurrentUserPayload
):
    result = await group_service.update_group(session, actor_id=payload["sub"], group_id=group_id, data=data)
    return _mutation_response(response, session, result)


@router.post("/groups/{group_id}/deactivate/", response_model=GroupView)
async def deactivate_group(
    group_id: UUID, data: RevisionRequest, response: Response, session: SessionDep, payload: CurrentUserPayload
):
    result = await group_service.deactivate_group(
        session, actor_id=payload["sub"], group_id=group_id, expected_revision=data.expected_revision
    )
    return _mutation_response(response, session, result)


@router.put("/groups/{group_id}/profiles/", response_model=GroupView)
async def replace_group_profiles(
    group_id: UUID, data: GroupProfilesReplace, response: Response, session: SessionDep, payload: CurrentUserPayload
):
    result = await group_service.replace_group_profiles(session, actor_id=payload["sub"], group_id=group_id, data=data)
    return _mutation_response(response, session, result)


@router.get("/groups/{group_id}/policy/", response_model=GroupSnapshot)
async def get_group_policy(group_id: UUID, response: Response, session: SessionDep, payload: CurrentUserPayload):
    response.headers["Cache-Control"] = "no-store"
    return await group_service.get_group_policy(session, actor_id=payload["sub"], group_id=group_id)


@router.get("/groups/{group_id}/scope/", response_model=GroupScopeView)
async def get_group_scope(group_id: UUID, session: SessionDep, payload: CurrentUserPayload):
    snapshot = await group_service.get_group_policy(session, actor_id=payload["sub"], group_id=group_id)
    return GroupScopeView(group_id=group_id, revision=snapshot.group.revision, scopes=snapshot.scopes)


@router.put("/groups/{group_id}/scope/", response_model=GroupScopeView)
async def replace_group_scope(
    group_id: UUID, data: GroupScopeReplace, response: Response, session: SessionDep, payload: CurrentUserPayload
):
    result = await group_service.replace_scope(session, actor_id=payload["sub"], group_id=group_id, data=data)
    return _mutation_response(response, session, result)


@router.get("/groups/{group_id}/caps/", response_model=GroupCapsView)
async def get_group_caps(group_id: UUID, session: SessionDep, payload: CurrentUserPayload):
    snapshot = await group_service.get_group_policy(session, actor_id=payload["sub"], group_id=group_id)
    return GroupCapsView(group_id=group_id, revision=snapshot.group.revision, **snapshot.caps.model_dump())


@router.put("/groups/{group_id}/caps/", response_model=GroupCapsView)
async def replace_group_caps(
    group_id: UUID, data: GroupCapsReplace, response: Response, session: SessionDep, payload: CurrentUserPayload
):
    result = await group_service.replace_caps(session, actor_id=payload["sub"], group_id=group_id, data=data)
    return _mutation_response(response, session, result)


@router.put("/groups/{group_id}/members/", response_model=GroupMembersView)
async def replace_group_members(
    group_id: UUID, data: GroupMembersReplace, response: Response, session: SessionDep, payload: CurrentUserPayload
):
    result = await membership_service.replace_group_members(
        session, actor_id=payload["sub"], group_id=group_id, data=data
    )
    return _mutation_response(response, session, result)
