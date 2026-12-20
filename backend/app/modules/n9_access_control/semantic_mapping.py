"""Reviewed Managed permission semantics for the local v20.6.1 + custom baseline."""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from app.core.permissions import PermissionRegistry
from app.modules.n9_access_control.policy_engine import Action, PermissionSemantics, ResourceKind

SEMANTIC_MAPPING_VERSION: Final = 1

_PROJECT = ResourceKind.PROJECT
_CONTEXT_FREE = ResourceKind.CONTEXT_FREE

# Labels are assigned by authoritative resource adapters for specific entry
# points. Source and operation boundaries are recorded in T18's mapping.md.
_REVIEWED = MappingProxyType(
    {
        "boq.create": PermissionSemantics("boq", Action.WRITE, {"boq": _PROJECT, "boq_collection": _PROJECT}),
        "boq.read": PermissionSemantics("boq", Action.READ, {"boq": _PROJECT, "boq_collection": _PROJECT}),
        "boq.update": PermissionSemantics("boq", Action.WRITE, {"boq": _PROJECT}),
        "boq.delete": PermissionSemantics("boq", Action.RESTRICTED, {"boq": _PROJECT}),
        "boq.export": PermissionSemantics("boq", Action.EXPORT, {"boq": _PROJECT}),
        "boq.import": PermissionSemantics("boq", Action.RESTRICTED, {"boq_import": _PROJECT}),
        "boq.branch_merge": PermissionSemantics("boq", Action.RESTRICTED, {"boq_branch_merge": _PROJECT}),
        "projects.create": PermissionSemantics("projects", Action.WRITE, {"project_creation": _CONTEXT_FREE}),
        "projects.read": PermissionSemantics("projects", Action.READ, {"project": _PROJECT}),
        "projects.update": PermissionSemantics("projects", Action.WRITE, {"project": _PROJECT}),
        "projects.delete": PermissionSemantics("projects", Action.RESTRICTED, {"project": _PROJECT}),
        "approval_routes.read": PermissionSemantics(
            "approval_routes",
            Action.READ,
            {
                "project_route_template": _PROJECT,
                "tenant_route_template": _CONTEXT_FREE,
                "project_approval_instance": _PROJECT,
            },
        ),
        "approval_routes.write": PermissionSemantics(
            "approval_routes",
            Action.RESTRICTED,
            {
                "project_route_template": _PROJECT,
                "tenant_route_template": _CONTEXT_FREE,
                "project_approval_instance": _PROJECT,
            },
        ),
        "approval_routes.decide": PermissionSemantics(
            "approval_routes", Action.RESTRICTED, {"project_approval_instance": _PROJECT}
        ),
        "approval_routes.manage": PermissionSemantics(
            "approval_routes",
            Action.RESTRICTED,
            {
                "project_route_template": _PROJECT,
                "tenant_route_template": _CONTEXT_FREE,
                "project_approval_instance": _PROJECT,
            },
        ),
        "enterprise_workflows.read": PermissionSemantics(
            "enterprise_workflows",
            Action.READ,
            {
                "project_workflow_definition": _PROJECT,
                "global_workflow_definition": _CONTEXT_FREE,
                "project_approval_request": _PROJECT,
            },
        ),
        "enterprise_workflows.manage": PermissionSemantics(
            "enterprise_workflows",
            Action.RESTRICTED,
            {"project_workflow_definition": _PROJECT, "global_workflow_definition": _CONTEXT_FREE},
        ),
        "enterprise_workflows.submit": PermissionSemantics(
            "enterprise_workflows", Action.WRITE, {"project_approval_request": _PROJECT}
        ),
        "enterprise_workflows.decide": PermissionSemantics(
            "enterprise_workflows", Action.RESTRICTED, {"project_approval_request": _PROJECT}
        ),
        "enterprise_workflows.cancel": PermissionSemantics(
            "enterprise_workflows", Action.RESTRICTED, {"project_approval_request": _PROJECT}
        ),
    }
)


def validated_permission_semantics(
    registry: PermissionRegistry, declarations: Mapping[str, PermissionSemantics] | None = None
) -> Mapping[str, PermissionSemantics]:
    """Validate live ownership for a fresh request-scoped PolicyEngine.

    The engine copies this mapping and checks live minimum roles on each
    decision. Rebuild the mapping for each request to observe ownership drift.
    """
    reviewed = dict(_REVIEWED)
    for key, declaration in (declarations or {}).items():
        existing = reviewed.get(key)
        if existing is not None:
            if (
                declaration.module != existing.module
                or declaration.operation != existing.operation
                or any(existing.resource_types.get(kind) != value for kind, value in declaration.resource_types.items())
            ):
                reviewed.pop(key)
        else:
            reviewed[key] = declaration

    owners: dict[str, list[str]] = {key: [] for key in reviewed}
    for module, permissions in registry.list_modules().items():
        for key in permissions:
            if key in owners:
                owners[key].append(module)

    return MappingProxyType(
        {
            key: semantics
            for key, semantics in reviewed.items()
            if owners[key] == [semantics.module] and registry.has(key)
        }
    )
