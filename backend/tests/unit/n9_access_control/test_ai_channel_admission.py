"""Live admission on unsupported chat and document retrieval paths."""

from contextlib import aclosing
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from sqlalchemy import update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app import database
from app.config import get_settings
from app.core.permissions import Role
from app.modules.doc_assistant import router as documents
from app.modules.doc_assistant import service as document_service
from app.modules.doc_assistant.core import Passage
from app.modules.erp_chat import router as chat
from app.modules.erp_chat import service as chat_service
from app.modules.erp_chat.schemas import StreamChatRequest
from app.modules.erp_chat.service import ERPChatService
from app.modules.n9_access_control.models import UserPolicy
from app.modules.users.service import create_access_token


async def switch_to_managed(factory, user_id):
    async with factory.begin() as session:
        await session.execute(update(UserPolicy).where(UserPolicy.user_id == user_id).values(mode="MANAGED"))


@pytest.mark.asyncio
async def test_managed_retrieval_stops_before_data_access(case, monkeypatch):
    factory, user, project, registry, _ = case
    registry.register_module_permissions("doc_assistant", {"doc_assistant.ask": Role.VIEWER})
    await shared.policy(case, group=False)

    async def unexpected(*args, **kwargs):
        pytest.fail("Called data access without authorization")

    monkeypatch.setattr(database, "async_session_factory", factory)
    monkeypatch.setattr(document_service, "collect_passages", unexpected)
    monkeypatch.setattr(ERPChatService, "_resolve_turn_context", unexpected)
    app = FastAPI()
    app.include_router(documents.router, prefix="/documents")
    app.include_router(chat.router, prefix="/chat")
    token = create_access_token(user, get_settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://fixture",
        headers={"Authorization": f"Bearer {token}"},
    ) as client:
        answer = await client.post(
            "/documents/ask", json={"project_id": str(project.id), "question": "Fixture question"}
        )
        stream = await client.post("/chat/stream/", json={"project_id": str(project.id), "message": "Fixture question"})
    assert answer.status_code == 403
    assert stream.status_code == 200
    assert "event: error" in stream.text
    assert "Managed operation is not admitted" in stream.text
    assert "event: session_id" not in stream.text


@pytest.mark.asyncio
async def test_chat_rechecks_when_tool_start_frame_resumes(case, monkeypatch):
    factory, user, project, *_ = case
    await shared.policy(case, mode="LEGACY", group=False)
    response = {
        "content": [{"type": "tool_use", "id": "fixture", "name": "propose_create_task", "input": {}}]
    }
    proposal = AsyncMock(side_effect=AssertionError("Proposal called after mode change"))
    monkeypatch.setattr(chat_service, "propose_tool_result", proposal)

    async with factory() as session:
        service = ERPChatService(session)
        monkeypatch.setattr(service, "_resolve_ai", AsyncMock(return_value=("anthropic", "fixture", None)))
        monkeypatch.setattr(service, "_call_round", AsyncMock(return_value=(None, response, 1)))
        request = StreamChatRequest(project_id=str(project.id), message="Fixture question")
        async with aclosing(service.stream_response(str(user.id), request, check_admission=True)) as frames:
            async for frame in frames:
                if frame.startswith("event: tool_start\n"):
                    break
                assert not frame.startswith("event: error\n"), frame
            else:
                pytest.fail("The stream never reached the tool dispatch boundary")

            await switch_to_managed(factory, user.id)
            remaining = [frame async for frame in frames]

    assert [frame.splitlines()[0] for frame in remaining] == ["event: error", "event: done"]
    assert "Managed operation is not admitted" in remaining[0]
    proposal.assert_not_called()


@pytest.mark.asyncio
async def test_document_rechecks_before_answer_generation(case, monkeypatch):
    factory, user, project, registry, _ = case
    registry.register_module_permissions("doc_assistant", {"doc_assistant.ask": Role.VIEWER})
    await shared.policy(case, mode="LEGACY", group=False)
    passage = Passage("fixture", "specification", "fixture", "Steel", "Structural steel must be galvanized.")
    monkeypatch.setattr(document_service, "collect_passages", AsyncMock(return_value=[passage]))
    calls = []

    async def llm(system, prompt):
        calls.append((system, prompt))
        assert len(calls) == 1, "Answer provider called after mode change"
        await switch_to_managed(factory, user.id)
        return '{"queries": ["structural steel"]}', 1

    async with factory() as session:
        service = document_service.DocAssistantService(session, llm=llm)
        with pytest.raises(HTTPException, match="Managed operation is not admitted"):
            await service.ask(
                project_id=project.id,
                user_id=user.id,
                role=user.role,
                question="Stahlbeschichtung",
                check_admission=True,
            )

    assert calls == [(document_service._EXPAND_SYSTEM, "Stahlbeschichtung")]


@pytest.mark.asyncio
async def test_agent_checks_policy_again_after_model_step(case):
    from app.core.managed_permission import guard_live_actor_admission
    from app.modules.ai_agents.base import Agent, AgentRunner, FunctionTool, ToolRegistry
    from app.modules.ai_agents.llm import ScriptedLLM

    factory, user, *_ = case
    await shared.policy(case, mode="LEGACY", group=False)

    async def unexpected():
        pytest.fail("Called tool after Managed admission changed")

    async def persist(step):
        if step.role == "tool_call":
            await switch_to_managed(factory, user.id)

    registry = ToolRegistry()
    registry.register(FunctionTool(name="read_fixture", description="Read fixture", input_schema={}, func=unexpected))
    agent = Agent(name="fixture", system_prompt="Fixture", allowed_tools=["read_fixture"])
    bridge = ScriptedLLM(script=[{"type": "tool_call", "name": "read_fixture", "args": {}}])
    async with factory() as session:

        async def check():
            await guard_live_actor_admission(session, user.id)

        runner = AgentRunner(bridge, on_step=persist, before_action=check)
        with pytest.raises(HTTPException, match="Managed operation is not admitted"):
            await runner.run(agent, "Read fixture", tool_registry=registry)
