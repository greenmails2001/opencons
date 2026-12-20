"""Native role synchronization preserves persisted Managed mode."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.config import get_settings
from app.core import demo_admin
from app.modules.scim.service import ScimError, ScimService
from app.modules.users.models import User
from app.modules.users.service import UserService


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["profile", "oidc", "scim"])
async def test_managed_promotion_is_rejected(case, monkeypatch, door):
    factory, account, *_ = case
    await shared.policy(case)
    settings = get_settings().model_copy(update={"oidc_require_link": False, "scim_allow_admin_groups": True})
    async with factory.begin() as session:
        if door == "scim":
            service = ScimService(session, settings, None, "/scim")

            async def groups_for_user(user_id):
                assert user_id == account.id
                return [SimpleNamespace(role="admin")]

            monkeypatch.setattr(service.repo, "groups_of_user", groups_for_user)
            user = await session.get(User, account.id)
            with pytest.raises(ScimError) as denied:
                await service._sync_role(user)
            assert denied.value.status == 409
        else:
            service = UserService(session, settings)
            if door == "oidc":
                with pytest.raises(HTTPException) as denied:
                    await service.oidc_login(
                        oidc_sub="fixture-sub",
                        oidc_issuer="https://fixture.test",
                        email=account.email,
                        full_name="Fixture",
                        role_from_groups="admin",
                    )
            else:
                with pytest.raises(HTTPException) as denied:
                    await service.update_profile(account.id, role="owner")
            assert denied.value.status_code == 409
    async with factory() as session:
        user = await session.get(User, account.id)
        assert user.role == "editor"
        assert user.oidc_sub is None


@pytest.mark.asyncio
@pytest.mark.parametrize(("mode", "target"), [("LEGACY", "admin"), ("MANAGED", "viewer")])
async def test_native_role_updates_that_preserve_policy_boundary(case, mode, target):
    factory, account, *_ = case
    await shared.policy(case, mode=mode)
    async with factory.begin() as session:
        user = await UserService(session, get_settings()).update_profile(account.id, role=target)
        assert user.role == target
        policy = (await session.scalars(select(shared.UserPolicy))).one()
        assert policy.mode == mode


@pytest.mark.asyncio
async def test_recovery_and_demo_skip_managed_account(case, monkeypatch):
    from app.cli import _promote_user_to_admin

    factory, account, *_ = case
    await shared.policy(case)
    monkeypatch.setattr(demo_admin, "DEMO_ADMIN_EMAIL", account.email)
    monkeypatch.setattr(demo_admin, "demo_admin_promotion_allowed", lambda: True)
    async with factory.begin() as session:
        with pytest.raises(HTTPException) as denied:
            await _promote_user_to_admin(session, account.email)
        assert denied.value.status_code == 409
        assert await demo_admin.reconcile_demo_admin_role(session) is False
        assert await session.scalar(select(User.role).where(User.id == account.id)) == "editor"
