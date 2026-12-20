"""Reviewed project-scoped financial approval and export resource bindings."""

from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import verify_project_access
from app.modules.finance import router as finance
from app.modules.finance.models import Invoice
from app.modules.n9_access_control.permission_gate import NativeResource, ResourceAdapter, bind_resource_adapter
from app.modules.n9_access_control.policy_engine import Action, ResourceContext, ResourceKind
from app.modules.n9_access_control.principal import Principal
from app.modules.procurement import router as procurement
from app.modules.procurement.models import PurchaseOrder
from app.modules.teams.access import team_visible_record
from app.modules.tendering import router as tendering
from app.modules.tendering.models import TenderPackage
from app.modules.variations import router as variations
from app.modules.variations.models import VariationRequest


def _record_adapter(
    module: str,
    entity_type: str,
    model,
    parameter: str,
    *,
    action: Action = Action.RESTRICTED,
    native_access=verify_project_access,
    visibility_type: str | None = None,
) -> ResourceAdapter:
    async def resolve(request: Request, session: AsyncSession, principal: Principal) -> NativeResource:
        try:
            record_id = UUID(str(request.path_params.get(parameter)))
        except (TypeError, ValueError) as exc:
            raise HTTPException(422, "Invalid resource identifier") from exc
        query = select(model.project_id).where(model.id == record_id)
        if visibility_type is not None:
            query = query.where(team_visible_record(model.project_id, visibility_type, model.id, UUID(principal.user_id)))
        project_id = await session.scalar(query.with_for_update())
        if project_id is None:
            raise HTTPException(404, "Resource not found")
        await native_access(project_id, principal.user_id, session)
        return NativeResource(
            ResourceContext(module, entity_type, str(record_id), str(project_id), principal.tenant_id, None, action),
            True,
        )

    return ResourceAdapter(module, entity_type, action, resolve, ResourceKind.PROJECT)


async def _finance_access(project_id, user_id, session):
    await finance._require_project_access(session, project_id, user_id)


async def _invoice_export(request: Request, session: AsyncSession, principal: Principal) -> NativeResource:
    try:
        project_id = UUID(request.query_params["project_id"])
    except (KeyError, ValueError) as exc:
        raise HTTPException(422, "Invalid project identifier") from exc
    await _finance_access(project_id, principal.user_id, session)
    return NativeResource(
        ResourceContext(
            "finance", "invoice_register", str(project_id), str(project_id), principal.tenant_id, None, Action.EXPORT
        ),
        True,
    )


def _tender_adapter(action: Action) -> ResourceAdapter:
    async def resolve(request: Request, session: AsyncSession, principal: Principal) -> NativeResource:
        try:
            package_id = UUID(str(request.path_params["package_id"]))
        except (KeyError, ValueError) as exc:
            raise HTTPException(422, "Invalid resource identifier") from exc
        package = await session.scalar(
            select(TenderPackage).where(
                TenderPackage.id == package_id,
                team_visible_record(TenderPackage.project_id, "tender_package", TenderPackage.id, UUID(principal.user_id)),
            ).with_for_update()
        )
        if package is None:
            raise HTTPException(404, "Tender package not found")
        await verify_project_access(package.project_id, principal.user_id, session)
        return NativeResource(
            ResourceContext(
                "tendering",
                "tender_package",
                str(package_id),
                str(package.project_id),
                principal.tenant_id,
                None,
                action,
            ),
            True,
        )

    return ResourceAdapter("tendering", "tender_package", action, resolve, ResourceKind.PROJECT)


def bind_financial_adapters(app: FastAPI) -> None:
    """Bind reviewed handlers while retaining their monetary and sealed-bid guards."""
    bind_resource_adapter(
        app,
        finance.approve_invoice,
        "finance.approve",
        _record_adapter(
            "finance", "invoice", Invoice, "invoice_id", native_access=_finance_access, visibility_type="invoice"
        ),
    )
    bind_resource_adapter(
        app,
        procurement.approve_purchase_order,
        "procurement.approve",
        _record_adapter("procurement", "purchase_order", PurchaseOrder, "po_id"),
    )
    adapter = _record_adapter("variations", "variation_request", VariationRequest, "vr_id")
    for endpoint in (variations.approve_variation_request, variations.reject_variation_request):
        bind_resource_adapter(app, endpoint, "variations.approve_request", adapter)
    bind_resource_adapter(
        app,
        finance.export_invoices,
        "finance.read",
        ResourceAdapter("finance", "invoice_register", Action.EXPORT, _invoice_export, ResourceKind.PROJECT),
    )
    bind_resource_adapter(
        app,
        tendering.export_bid_comparison_xlsx,
        "tendering.comparison.read",
        _tender_adapter(Action.EXPORT),
    )
    bind_resource_adapter(app, tendering.apply_tender_winner, "tendering.award", _tender_adapter(Action.RESTRICTED))
