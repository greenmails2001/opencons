"""Close an EVM period through the API on rollback-isolated PostgreSQL."""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from decimal import Decimal

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.dependencies import get_current_user_payload, get_session
from app.modules.full_evm.permissions import register_full_evm_permissions
from app.modules.full_evm.router import router
from app.modules.full_evm.validators import register_full_evm_rules
from app.modules.projects.models import Project
from app.modules.teams.models import Team, TeamMembership
from app.modules.users.models import User
from tests._pg import transactional_session

API = "/api/v1/full-evm"


@asynccontextmanager
async def _api():
    register_full_evm_permissions()
    register_full_evm_rules()
    async with transactional_session() as session:
        users = {
            name: User(
                email=f"period-close-{uuid.uuid4()}@example.test",
                full_name=name,
                hashed_password="x",
                role=role,
                is_active=True,
            )
            for name, role in {
                "requester": "manager",
                "approver": "admin",
                "team_manager": "manager",
                "outsider": "manager",
            }.items()
        }
        session.add_all(users.values())
        await session.flush()
        project = Project(name="Riverside Clinic", owner_id=users["requester"].id, currency="EUR")
        session.add(project)
        await session.flush()
        team = Team(project_id=project.id, name="Project Controls", is_default=True)
        session.add(team)
        await session.flush()
        session.add(TeamMembership(team_id=team.id, user_id=users["team_manager"].id))
        await session.flush()
        app = FastAPI()
        app.include_router(router, prefix=API)
        actor = users["requester"]

        def authenticate(user):
            nonlocal actor
            actor = users[user]

        async def current_session():
            yield session

        app.dependency_overrides[get_session] = current_session
        app.dependency_overrides[get_current_user_payload] = lambda: {
            "sub": str(actor.id),
            "role": actor.role,
            "permissions": [],
        }
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client, project, users, authenticate


async def _baseline(client, project, *, name="Original baseline", approve=True):
    result = await client.post(
        f"{API}/baselines/",
        json={
            "project_id": str(project.id),
            "name": name,
            "bac": "1000000",
            "currency": project.currency,
            "start_date": "2026-01-01",
            "finish_date": "2026-03-31",
            "periods": [
                {"period_end": "2026-01-31", "planned_value": "250000"},
                {"period_end": "2026-02-28", "planned_value": "600000"},
                {"period_end": "2026-03-31", "planned_value": "1000000"},
            ],
        },
    )
    assert result.status_code == 201, result.text
    baseline_id = result.json()["id"]
    path = f"{API}/baselines/{baseline_id}"
    if approve:
        approved = await client.post(f"{path}/approve/")
        assert approved.status_code == 200, approved.text
    return path, baseline_id


async def _measurement(client, path):
    result = await client.post(f"{path}/measures/", json={"data_date": "2026-02-28", "ev": "540000", "ac": "600000"})
    assert result.status_code == 201, result.text
    return result.json()


def _request_body(measurement):
    return {"measure_id": measurement["id"], "ac_reference": "GL export, February project ledger"}


async def _request(client, path, measurement):
    result = await client.post(f"{path}/period-closes/", json=_request_body(measurement))
    assert result.status_code == 201, result.text
    return result.json()


def _approval_path(close):
    return f"{API}/period-closes/{close['id']}/approve/"


@pytest.mark.asyncio
async def test_period_close_separates_request_and_approval_and_preserves_snapshot_on_rebaseline():
    async with _api() as (client, project, users, authenticate):
        path, baseline_id = await _baseline(client, project)
        measurement = await _measurement(client, path)
        requested = await _request(client, path, measurement)
        assert requested["status"] == "submitted"
        assert requested["requested_by"] == str(users["requester"].id)
        assert requested["approved_by"] is None
        denied = await client.post(_approval_path(requested))
        assert denied.status_code == 409, denied.text

        authenticate("approver")
        result = await client.post(_approval_path(requested))
        assert result.status_code == 200, result.text
        approved = result.json()
        assert approved["status"] == "closed"
        assert approved["approved_by"] == str(users["approver"].id)
        assert approved["baseline_id"] == baseline_id
        assert approved["project_id"] == str(project.id)
        assert approved["measure_id"] == measurement["id"]
        assert approved["data_date"] == measurement["data_date"]
        assert approved["ac_reference"] == _request_body(measurement)["ac_reference"]
        for metric in ("pv", "ev", "ac", "bac", "spi", "cpi"):
            assert Decimal(approved[metric]) == Decimal(measurement[metric])

        await _baseline(client, project, name="Re-baseline 1")
        archive = await client.get(f"{path}/period-closes/")
        assert archive.status_code == 200, archive.text
        assert archive.json()["items"] == [approved]
        assert (await client.get(f"{path}/")).json()["status"] == "superseded"


@pytest.mark.asyncio
async def test_period_close_requires_an_approved_baseline_and_a_source_reference():
    async with _api() as (client, project, _users, _authenticate):
        path, _ = await _baseline(client, project, approve=False)
        measurement = await _measurement(client, path)
        draft = await client.post(f"{path}/period-closes/", json=_request_body(measurement))
        assert draft.status_code == 409, draft.text

        approved = await client.post(f"{path}/approve/")
        assert approved.status_code == 200, approved.text
        for payload in ({"measure_id": measurement["id"]}, _request_body(measurement) | {"ac_reference": " "}):
            missing_source = await client.post(f"{path}/period-closes/", json=payload)
            assert missing_source.status_code == 422, missing_source.text


@pytest.mark.asyncio
async def test_period_close_prevents_deleting_or_rerecording_a_linked_measure():
    async with _api() as (client, project, _users, authenticate):
        path, _ = await _baseline(client, project)
        measurement = await _measurement(client, path)
        requested = await _request(client, path, measurement)
        for approved in (False, True):
            if approved:
                authenticate("approver")
                result = await client.post(_approval_path(requested))
                assert result.status_code == 200, result.text
            blocked = await client.delete(f"{API}/measures/{measurement['id']}/")
            assert blocked.status_code == 409, blocked.text
            blocked = await client.post(
                f"{path}/measures/", json={"data_date": measurement["data_date"], "ev": "550000", "ac": "610000"}
            )
            assert blocked.status_code == 409, blocked.text
        result = await client.get(f"{API}/measures/{measurement['id']}/")
        assert result.status_code == 200, result.text
        unchanged = result.json()
        for field in ("id", "baseline_id", "data_date", "updated_at"):
            assert unchanged[field] == measurement[field]
        for field in ("pv", "ev", "ac", "bac", "spi", "cpi"):
            assert Decimal(unchanged[field]) == Decimal(measurement[field])


@pytest.mark.asyncio
@pytest.mark.tenant_isolation
async def test_period_close_is_scoped_to_the_baseline_and_project():
    async with _api() as (client, project, _users, authenticate):
        other, _ = await _baseline(client, project, name="Tender baseline", approve=False)
        foreign_measurement = await _measurement(client, other)
        path, _ = await _baseline(client, project)
        rejected = await client.post(f"{path}/period-closes/", json=_request_body(foreign_measurement))
        assert rejected.status_code == 404, rejected.text

        requested = await _request(client, path, await _measurement(client, path))
        authenticate("outsider")
        for result in (await client.get(f"{path}/period-closes/"), await client.post(_approval_path(requested))):
            assert result.status_code == 404, result.text


@pytest.mark.asyncio
@pytest.mark.tenant_isolation
async def test_non_owner_project_manager_can_read_and_approve_a_period_close():
    async with _api() as (client, project, users, authenticate):
        path, baseline_id = await _baseline(client, project)
        measure = await _measurement(client, path)
        requested = await _request(client, path, measure)
        manager = users["team_manager"]
        assert manager.role == "manager" and manager.id != project.owner_id
        authenticate("team_manager")

        baselines = await client.get(f"{API}/baselines/", params={"project_id": str(project.id)})
        assert baselines.status_code == 200, baselines.text
        assert [row["id"] for row in baselines.json()["items"]] == [baseline_id]
        baseline = await client.get(f"{path}/")
        assert baseline.status_code == 200, baseline.text
        assert baseline.json()["id"] == baseline_id
        measures = await client.get(f"{path}/measures/")
        assert measures.status_code == 200, measures.text
        assert [row["id"] for row in measures.json()["items"]] == [measure["id"]]
        closes = await client.get(f"{path}/period-closes/")
        assert closes.status_code == 200, closes.text
        assert [row["id"] for row in closes.json()["items"]] == [requested["id"]]

        reviewed = await client.post(_approval_path(requested))
        assert reviewed.status_code == 200, reviewed.text
        assert reviewed.json()["status"] == "closed"
        assert reviewed.json()["approved_by"] == str(manager.id)


@pytest.mark.asyncio
async def test_rejecting_close_releases_measure_but_retains_original_metrics_and_reason():
    async with _api() as (client, project, _users, authenticate):
        path, _ = await _baseline(client, project)
        measurement = await _measurement(client, path)
        requested = await _request(client, path, measurement)
        rejected_path = f"{API}/period-closes/{requested['id']}/reject/"
        authenticate("approver")
        reason = "The ledger omitted supplier accruals"
        rejected = await client.post(rejected_path, json={"reason": reason})
        assert rejected.status_code == 200, rejected.text
        after_reject = rejected.json()
        assert after_reject["status"] == "rejected"
        assert reason in rejected.text

        result = await client.post(
            f"{path}/measures/", json={"data_date": measurement["data_date"], "ev": "550000", "ac": "610000"}
        )
        assert result.status_code == 201, result.text
        revised = result.json()
        assert revised["id"] == measurement["id"]
        assert Decimal(revised["ac"]) != Decimal(measurement["ac"])
        replacement = await _request(client, path, revised)
        assert replacement["id"] != requested["id"]

        archive = (await client.get(f"{path}/period-closes/")).json()
        assert archive["total"] == 2
        first = next(entry for entry in archive["items"] if entry["id"] == requested["id"])
        assert first == after_reject
        assert Decimal(first["ac"]) == Decimal(measurement["ac"])


@pytest.mark.asyncio
async def test_period_cannot_be_closed_twice_after_rebaseline():
    async with _api() as (client, project, _users, authenticate):
        path, _ = await _baseline(client, project)
        measurement = await _measurement(client, path)
        requested = await _request(client, path, measurement)
        authenticate("approver")
        result = await client.post(_approval_path(requested))
        assert result.status_code == 200, result.text
        replacement, _ = await _baseline(client, project, name="Re-baseline 1")
        another_measure = await _measurement(client, replacement)
        duplicate = await client.post(f"{replacement}/period-closes/", json=_request_body(another_measure))
        assert duplicate.status_code == 409, duplicate.text


@pytest.mark.asyncio
async def test_submitted_period_requires_the_same_approved_baseline_when_reviewed():
    async with _api() as (client, project, _users, authenticate):
        path, _ = await _baseline(client, project)
        requested = await _request(client, path, await _measurement(client, path))
        authenticate("approver")
        await _baseline(client, project, name="Re-baseline 1")

        stale = await client.post(_approval_path(requested))
        assert stale.status_code == 409, stale.text
        assert (await client.get(f"{path}/period-closes/")).json()["items"] == [requested]

        reject_path = f"{API}/period-closes/{requested['id']}/reject/"
        rejected = await client.post(reject_path, json={"reason": "Measure against the revised baseline"})
        assert rejected.status_code == 200, rejected.text
        assert rejected.json()["status"] == "rejected"
