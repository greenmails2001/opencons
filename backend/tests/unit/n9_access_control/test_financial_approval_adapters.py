"""Native finance/variation/PO approval handlers use the same bounded grant engine."""

from decimal import Decimal

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.config import get_settings
from app.core.permissions import Role
from app.modules.finance import router as finance
from app.modules.finance.models import Invoice
from app.modules.n9_access_control.financial_adapters import bind_financial_adapters
from app.modules.n9_access_control.models import GroupOverride, GroupScope, PermissionProfile, ProfileModule, UserGroup
from app.modules.procurement import router as procurement
from app.modules.procurement.models import PurchaseOrder, PurchaseOrderItem
from app.modules.projects.models import Project
from app.modules.users.models import User
from app.modules.users.service import create_access_token
from app.modules.variations import router as variations
from app.modules.variations.models import VariationRequest


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "module,scenario,expected",
    [
        ("finance", "omitted", 403),
        ("finance", "scope", 403),
        ("finance", "foreign", 404),
        ("finance", "invalid_state", 400),
        ("finance", "allow", 200),
        ("finance", "group_view", 403),
        ("procurement", "omitted", 403),
        ("procurement", "scope", 403),
        ("procurement", "invalid_state", 409),
        ("procurement", "idempotent", 200),
        ("procurement", "allow", 200),
        ("variations", "omitted", 403),
        ("variations", "scope", 403),
        ("variations", "high_value", 403),
        ("variations", "decided_high_value", 403),
        ("variations", "signed", 403),
        ("variations", "frozen_total", 403),
        ("variations", "allow", 200),
        ("variations", "reject", 200),
    ],
)
async def test_financial_approvals(case, module, scenario, expected):
    factory, user, project, registry, _ = case
    key = {
        "finance": "finance.approve",
        "procurement": "procurement.approve",
        "variations": "variations.approve_request",
    }[module]
    registry.register_module_permissions(module, {key: Role.MANAGER})
    if module == "variations":
        registry.register_module_permissions(module, {key: Role.MANAGER, "variations.approve_high_value": Role.ADMIN})
    async with factory.begin() as session:
        user.role = "manager"
        await session.execute(update(User).where(User.id == user.id).values(role="manager"))
        other = Project(name="Other", owner_id=user.id)
        session.add(other)
        await session.flush()
        if scenario == "foreign":
            owner = User(email="foreign@example.test", hashed_password="fixture", role="manager")
            session.add(owner)
            await session.flush()
            await session.execute(update(Project).where(Project.id == project.id).values(owner_id=owner.id))
        invoice = Invoice(
            project_id=project.id,
            invoice_number="INV1",
            invoice_date="2026-12-01",
            invoice_direction="receivable",
            status="paid" if module == "finance" and scenario == "invalid_state" else "draft",
        )
        po = PurchaseOrder(
            project_id=project.id,
            po_number="PO1",
            status=(
                "issued"
                if module == "procurement" and scenario == "invalid_state"
                else "approved"
                if module == "procurement" and scenario == "idempotent"
                else "draft"
            ),
        )
        variation = VariationRequest(
            project_id=project.id,
            code="VR1",
            status="submitted",
            estimated_cost_impact=Decimal("200000") if scenario == "high_value" else Decimal("1"),
            submitted_boq_total=Decimal("200000") if scenario == "frozen_total" else None,
            currency="EUR",
        )
        session.add_all([invoice, po, variation])
        if module == "procurement" and scenario == "allow":
            po.vendor_contact_id = str(user.id)
            po.currency_code = "EUR"
            po.amount_subtotal = po.amount_total = "100"
            await session.flush()
            session.add(
                PurchaseOrderItem(
                    po_id=po.id,
                    description="Cement",
                    quantity="1",
                    unit="ton",
                    unit_rate="100",
                    amount="100",
                    cost_category="materials",
                )
            )
    await shared.policy(case, group=False)
    async with factory.begin() as session:
        await shared.add_grant(
            session, user.id, selected=shared.KEY if scenario == "omitted" else key, scope="PROJECT_SET"
        )
        group = (await session.scalars(select(UserGroup))).one()
        session.add(
            GroupScope(
                tenant_id=shared.NS, group_id=group.id, project_id=other.id if scenario == "scope" else project.id
            )
        )
        await session.execute(update(PermissionProfile).values(base_role="manager"))
        await session.execute(update(ProfileModule).values(module_key=module, access_level="FULL"))
        if scenario == "group_view":
            session.add(
                GroupOverride(
                    tenant_id=shared.NS, group_id=group.id, kind="MODULE_CAP", key=module, access_level="VIEW"
                )
            )
    app = FastAPI()
    bind_financial_adapters(app)
    endpoints = {endpoint for endpoint, _ in app.state.n9_permission_adapters}
    for router in (finance.router, procurement.router, variations.router):
        app.router.routes.extend(
            route
            for route in router.routes
            if getattr(route, "endpoint", None) in endpoints
            and route.endpoint.__module__.startswith(f"app.modules.{module}.")
        )
    token = create_access_token(user, get_settings())
    if module == "finance":
        path = f"/{invoice.id}/approve/"
    elif module == "procurement":
        path = f"/{po.id}/approve/"
    else:
        path = f"/variation-requests/{variation.id}/{'reject' if scenario == 'reject' else 'approve'}"
    data = {"decided_amount": "200000"} if scenario == "decided_high_value" else None
    if scenario == "signed":
        data = {"decided_amount": "-200000"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        response = await client.post(path, json=data, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == expected, response.text[:500]
    async with factory() as session:
        assert (await session.get(Invoice, invoice.id)).status == (
            "approved" if module == "finance" and scenario == "allow" else invoice.status
        )
        assert (await session.get(PurchaseOrder, po.id)).status == (
            "approved" if module == "procurement" and scenario == "allow" else po.status
        )
        assert (await session.get(VariationRequest, variation.id)).status == (
            "rejected"
            if scenario == "reject"
            else "approved"
            if scenario == "allow" and module == "variations"
            else "submitted"
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "module,scenario,expected",
    [
        ("finance", "allow", 200),
        ("finance", "scope", 403),
        ("finance", "view", 403),
        ("tendering", "allow", 200),
        ("tendering", "sealed", 409),
        ("tendering", "linked_project", 404),
        ("tendering", "hidden_package", 404),
        ("tendering", "hidden_boq", 404),
        ("tendering", "award_hidden_boq", 404),
        ("tendering", "visible_boq", 200),
        ("tendering", "scope", 403),
        ("tendering", "omitted", 403),
        ("tendering", "foreign_bid", 404),
        ("tendering", "award_sealed", 409),
        ("tendering", "award_allow", 200),
    ],
)
async def test_financial_exports_and_tender_boundaries(case, module, scenario, expected):
    from io import BytesIO

    from openpyxl import load_workbook

    from app.modules.boq.models import BOQ
    from app.modules.tendering import router as tendering
    from app.modules.tendering.models import TenderBid, TenderPackage, TenderSealing
    from app.modules.teams.models import EntityVisibility, Team, TeamMembership

    factory, user, project, registry, _ = case
    award = scenario in {"foreign_bid", "award_sealed", "award_allow", "award_hidden_boq"}
    key = "finance.read" if module == "finance" else "tendering.award" if award else "tendering.comparison.read"
    registry.register_module_permissions(module, {key: Role.MANAGER if award else Role.VIEWER})
    async with factory.begin() as session:
        if award:
            user.role = "manager"
            await session.execute(update(User).where(User.id == user.id).values(role="manager"))
        other = Project(name="Other project", owner_id=user.id)
        session.add(other)
        await session.flush()
        if module == "finance":
            for invoice_project, number in ((project, "ALLOWED-ONLY"), (other, "OTHER-PROJECT")):
                session.add(
                    Invoice(
                        project_id=invoice_project.id,
                        invoice_number=number,
                        invoice_date="2026-12-01",
                        invoice_direction="receivable",
                    )
                )
            path = f"/invoices/export/?project_id={project.id}"
        else:
            estimate = BOQ(project_id=other.id if scenario == "linked_project" else project.id, name="Estimate")
            package = TenderPackage(project_id=project.id, name="Package", status="evaluating")
            another = TenderPackage(project_id=other.id, name="Another package")
            session.add_all([estimate, package, another])
            await session.flush()
            package.boq_id = estimate.id
            bid = TenderBid(
                package_id=another.id if scenario == "foreign_bid" else package.id, company_name="Fixture Bidder"
            )
            if scenario == "award_allow":
                bid.status = "submitted"
                bid.total_amount = "100"
                bid.currency = project.currency
            session.add(bid)
            if scenario in {"hidden_package", "hidden_boq", "award_hidden_boq", "visible_boq"}:
                owner = User(email="tender-owner@example.test", hashed_password="fixture", role="manager")
                session.add(owner)
                await session.flush()
                await session.execute(update(Project).where(Project.id == project.id).values(owner_id=owner.id))
                member_team = Team(project_id=project.id, name="Member")
                private_team = Team(project_id=project.id, name="Private")
                session.add_all([member_team, private_team])
                await session.flush()
                session.add(TeamMembership(team_id=member_team.id, user_id=user.id))
                if scenario == "visible_boq":
                    session.add(TeamMembership(team_id=private_team.id, user_id=user.id))
                session.add(EntityVisibility(
                    team_id=private_team.id,
                    entity_type="tender_package" if scenario == "hidden_package" else "boq",
                    entity_id=str(package.id if scenario == "hidden_package" else estimate.id),
                ))
            if scenario in {"sealed", "award_sealed"}:
                session.add(TenderSealing(package_id=package.id))
            await session.flush()
            path = (
                f"/packages/{package.id}/apply-winner/?bid_id={bid.id}"
                if award
                else f"/packages/{package.id}/comparison/export/"
            )
    await shared.policy(case, group=False)
    async with factory.begin() as session:
        await shared.add_grant(
            session, user.id, selected=shared.KEY if scenario == "omitted" else key, scope="PROJECT_SET"
        )
        if award:
            await session.execute(update(PermissionProfile).values(base_role="manager"))
        group = (await session.scalars(select(UserGroup))).one()
        session.add(
            GroupScope(
                tenant_id=shared.NS, group_id=group.id, project_id=other.id if scenario == "scope" else project.id
            )
        )
        await session.execute(
            update(ProfileModule).values(module_key=module, access_level="VIEW" if scenario == "view" else "FULL")
        )
    app = FastAPI()
    bind_financial_adapters(app)
    endpoint = (
        finance.export_invoices
        if module == "finance"
        else tendering.apply_tender_winner
        if award
        else tendering.export_bid_comparison_xlsx
    )
    native_router = finance.router if module == "finance" else tendering.router
    app.router.routes.extend(route for route in native_router.routes if getattr(route, "endpoint", None) is endpoint)
    token = create_access_token(user, get_settings())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        response = await client.request("POST" if award else "GET", path, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == expected, response.text[:500]
    if expected == 200 and not award:
        workbook = load_workbook(BytesIO(response.content), read_only=True)
        try:
            cells = {
                cell
                for sheet in workbook
                for row in sheet.iter_rows(values_only=True)
                for cell in row
                if isinstance(cell, str)
            }
        finally:
            workbook.close()
        if module == "finance":
            assert "ALLOWED-ONLY" in cells and "OTHER-PROJECT" not in cells
        else:
            assert any("Fixture Bidder" in cell for cell in cells)
    if award:
        async with factory() as session:
            assert (await session.get(TenderPackage, package.id)).status == (
                "awarded" if expected == 200 else "evaluating"
            )
            assert (await session.get(TenderBid, bid.id)).status == ("accepted" if expected == 200 else "pending")
