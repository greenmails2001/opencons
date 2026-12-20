#!/usr/bin/env python3
"""Read-only N9 authorization inventory; never changes application or policy state.

AST mode scans every Python source under backend, including tests. Runtime mode
imports the actual checkout; lifespan requires an explicitly named disposable DB.
This is an audit, not an authorization policy generator: unknown operations stay
BLOCKED pending verified adapters and tests. No method-to-permission guessing.
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import csv
import hashlib
import inspect
import json
import os
import subprocess
from pathlib import Path
import sys
from typing import Any
from urllib.parse import urlsplit

AUTH_CALLS = {
    "RequirePermission",
    "RequirePermissionOrApiKey",
    "RequireRole",
    "role_has_permission",
    "get_role_permissions",
    "_resolve_role",
    "get_current_user_payload",
    "get_optional_user_payload",
    "get_current_user",
    "resolve_api_key_principal",
    "key_scopes_allow",
    "verify_project_access",
    "accessible_project_ids",
    "rls_request_context",
    "hidden_entity_ids",
    "check_entity_access",
    "_require_delete_right",
    "_caller_role_satisfies",
    "_require_step_role",
    "register_module_permissions",
    "set_min_role",
    "decode_access_token",
    "verify_token",
    "decode_jwt",
}
ROUTE_DECORATORS = {
    "get",
    "post",
    "put",
    "patch",
    "delete",
    "head",
    "options",
    "trace",
    "websocket",
    "api_route",
    "route",
}
AUTH_TOKENS = {
    "role",
    "roles",
    "permissions",
    "permission",
    "owner_id",
    "created_by",
    "created_by_id",
    "assignee_id",
    "tenant_id",
    "project_id",
    "user_id",
}
CSV_FIELDS = [
    "operation",
    "source",
    "line",
    "symbol",
    "native_gate",
    "subject",
    "resource",
    "desired_policy",
    "test",
    "status",
]


def save_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str) + "\n")


def safe_expr(node: ast.AST | None) -> str:
    return ast.unparse(node) if node is not None else ""


def name_of(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return name_of(node.value) + "." + node.attr
    if isinstance(node, ast.Call):
        return name_of(node.func)
    return ""


def tokens(node: ast.AST) -> set[str]:
    found = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
            found.add(n.id)
        elif isinstance(n, ast.Attribute):
            found.add(n.attr)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str):
            found.add(n.value)
    return found


class AuditVisitor(ast.NodeVisitor):
    def __init__(self, path: str):
        self.path = path
        self.scope: list[str] = []
        self.imports: dict[str, str] = {}
        self.callsites: list[dict[str, Any]] = []
        self.routes: list[dict[str, Any]] = []
        self.comparisons: list[dict[str, Any]] = []
        self.mounts: list[dict[str, Any]] = []
        self.permission_declarations: list[dict[str, Any]] = []

    def record(
        self, node: ast.AST, kind: str, expression: str, **extra: Any
    ) -> dict[str, Any]:
        return {
            "source": self.path,
            "line": node.lineno,
            "symbol": ".".join(self.scope),
            "kind": kind,
            "expression": expression,
            **extra,
        }

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            self.imports[alias.asname or alias.name] = (
                (node.module or "") + "." + alias.name
            )

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.imports[alias.asname or alias.name] = alias.name

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self.scope.append(node.name)
        for dec in node.decorator_list:
            if not isinstance(dec, ast.Call):
                continue
            callee = name_of(dec.func)
            if callee.rsplit(".", 1)[-1] in ROUTE_DECORATORS:
                literal_path = (
                    dec.args[0].value
                    if dec.args and isinstance(dec.args[0], ast.Constant)
                    else None
                )
                self.routes.append(
                    self.record(
                        node,
                        "route_declaration",
                        safe_expr(dec),
                        router=callee.rsplit(".", 1)[0],
                        path=literal_path,
                        decorator=callee,
                        signature=safe_expr(node.args),
                    )
                )
        self.generic_visit(node)
        self.scope.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Call(self, node: ast.Call) -> None:
        callee = name_of(node.func)
        pieces = callee.split(".")
        resolved = self.imports.get(pieces[0], pieces[0]) + (
            "." + ".".join(pieces[1:]) if len(pieces) > 1 else ""
        )
        short = resolved.rsplit(".", 1)[-1]
        if short in AUTH_CALLS or any(
            t in short.lower()
            for t in (
                "permission",
                "authorize",
                "require_role",
                "require_admin",
                "check_access",
                "verify_access",
                "require_access",
            )
        ):
            self.callsites.append(
                self.record(
                    node,
                    "authorization_call",
                    safe_expr(node),
                    callee=callee,
                    resolved_callee=resolved,
                )
            )
        if short in {
            "include_router",
            "mount",
            "add_api_route",
            "add_api_websocket_route",
        }:
            self.mounts.append(
                self.record(node, "route_mount", safe_expr(node), callee=callee)
            )
        if short == "register_module_permissions":
            self.permission_declarations.append(
                self.record(
                    node, "permission_registration", safe_expr(node), callee=callee
                )
            )
        self.generic_visit(node)

    def visit_Compare(self, node: ast.Compare) -> None:
        detected = {
            t
            for t in tokens(node)
            if t in AUTH_TOKENS
            or any(k in t.lower() for k in ("role", "permission", "owner", "assignee"))
        }
        if detected:
            self.comparisons.append(
                self.record(
                    node,
                    "direct_role_owner_comparison",
                    safe_expr(node),
                    subject_tokens=sorted(detected),
                )
            )
        self.generic_visit(node)


def ast_inventory(root: Path, out: Path) -> dict[str, Any]:
    files = sorted(
        p
        for p in (root / "backend").rglob("*.py")
        if not {".venv", "venv", "__pycache__", "node_modules"} & set(p.parts)
    )
    result: dict[str, Any] = {
        k: []
        for k in (
            "routes",
            "callsites",
            "comparisons",
            "mounts",
            "permission_declarations",
            "parse_errors",
        )
    }
    hashes = {}
    for p in files:
        rel = p.relative_to(root).as_posix()
        data = p.read_bytes()
        hashes[rel] = hashlib.sha256(data).hexdigest()
        try:
            tree = ast.parse(data, filename=rel)
        except (SyntaxError, UnicodeDecodeError) as exc:
            result["parse_errors"].append({"source": rel, "error": str(exc)})
            continue
        visitor = AuditVisitor(rel)
        visitor.visit(tree)
        for key in (
            "routes",
            "callsites",
            "comparisons",
            "mounts",
            "permission_declarations",
        ):
            result[key].extend(getattr(visitor, key))
    result["summary"] = {
        "files_scanned": len(files),
        **{k: len(v) for k, v in result.items()},
        "scope": "all backend Python including tests; excludes venv/cache only",
        "interpretation": "syntactic inventory; no implied security coverage or inferred grants",
        "source_manifest_sha256": hashlib.sha256(
            json.dumps(hashes, sort_keys=True).encode()
        ).hexdigest(),
    }
    save_json(out / "ast-inventory.json", result)
    save_json(out / "ast-source-sha256.json", hashes)
    with (out / "coverage.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for row in result["routes"] + result["callsites"] + result["comparisons"]:
            writer.writerow(
                {
                    "operation": row["expression"],
                    "source": row["source"],
                    "line": row["line"],
                    "symbol": row["symbol"],
                    "native_gate": row.get(
                        "resolved_callee",
                        "direct condition; inspect enclosing control flow",
                    ),
                    "subject": ",".join(row.get("subject_tokens", []))
                    or "resolve authenticated subject at callsite",
                    "resource": "requires authoritative resource adapter",
                    "desired_policy": "native AND same-grant bounded overlay; unknown denied",
                    "test": "AUTH-01..31; exact adapter test pending",
                    "status": "TEST_SOURCE"
                    if "/tests/" in row["source"]
                    else "BLOCKED_PENDING_ENFORCEMENT",
                }
            )
    return result["summary"]


def dependency_rows(
    dependant: Any, seen: set[int] | None = None
) -> list[dict[str, Any]]:
    seen = seen or set()
    if dependant is None or id(dependant) in seen:
        return []
    seen.add(id(dependant))
    call = getattr(dependant, "call", None)
    attrs = {}
    for name in (
        "permission",
        "permission_key",
        "min_role",
        "role",
        "required",
        "required_role",
        "roles",
    ):
        if hasattr(call, name):
            attrs[name] = getattr(call, name)
    row = {
        "call": getattr(call, "__module__", "")
        + "."
        + getattr(call, "__qualname__", type(call).__name__),
        "constraints": attrs,
    }
    return [row] + [
        r
        for child in getattr(dependant, "dependencies", ())
        for r in dependency_rows(child, seen)
    ]


def walk_effective_routes(routes: Any, prefix: str = "", included: bool = True):
    """Mirror native served_routes while retaining hidden include-context metadata."""
    for route in routes:
        original = getattr(route, "original_router", None)
        if original is not None:
            context = getattr(route, "include_context", None)
            route_prefix = getattr(context, "prefix", "") or ""
            schema = getattr(context, "include_in_schema", True)
            yield from walk_effective_routes(
                original.routes, prefix + route_prefix, included and schema
            )
        elif isinstance(getattr(route, "path", None), str):
            yield (
                prefix + route.path,
                route,
                included and getattr(route, "include_in_schema", True),
            )


def inherited_dependency_map(
    routes: Any, prefix: str = "", inherited: tuple = ()
) -> dict:
    """Retain native include-router dependency additions (FastAPI deferred includes)."""
    from fastapi.dependencies.utils import get_dependant

    result = {}
    for route in routes:
        original = getattr(route, "original_router", None)
        if original is not None:
            context = getattr(route, "include_context", None)
            more = tuple(getattr(context, "dependencies", ()) or ())
            result.update(
                inherited_dependency_map(
                    original.routes,
                    prefix + (getattr(context, "prefix", "") or ""),
                    inherited + more,
                )
            )
        elif isinstance(getattr(route, "path", None), str):
            path = prefix + route.path
            rows = []
            for dep in inherited:
                call = getattr(dep, "dependency", None)
                if call is not None:
                    rows.extend(dependency_rows(get_dependant(path=path, call=call)))
            result[(path, id(route))] = rows
    return result


def runtime_snapshot(app: Any, out: Path, phase: str) -> dict[str, Any]:
    from app.core.module_loader import served_routes, module_loader
    from app.core.permissions import (
        permission_registry,
        Role,
        ROLE_ALIASES,
        ROLE_HIERARCHY,
    )

    rows = []
    inherited = inherited_dependency_map(app.routes)
    native = list(served_routes(app))
    effective = list(walk_effective_routes(app.routes))
    assert [(p, id(r)) for p, r in native] == [(p, id(r)) for p, r, _ in effective], (
        "route traversal diverged from native served_routes"
    )
    for path, route, include_in_schema in effective:
        endpoint = getattr(route, "endpoint", None)
        try:
            source = inspect.getsourcefile(endpoint)
            line = inspect.getsourcelines(endpoint)[1]
        except (TypeError, OSError):
            source, line = None, None
        rows.append(
            {
                "path": path,
                "methods": sorted(getattr(route, "methods", None) or ["WEBSOCKET"]),
                "name": getattr(route, "name", None),
                "operation_id": getattr(route, "operation_id", None),
                "include_in_schema": include_in_schema,
                "endpoint": getattr(endpoint, "__module__", "")
                + "."
                + getattr(endpoint, "__qualname__", ""),
                "source": source,
                "line": line,
                "dependencies": dependency_rows(getattr(route, "dependant", None))
                + inherited.get((path, id(route)), []),
                "managed_status": "BLOCKED_PENDING_CLASSIFICATION_AND_ENFORCEMENT",
            }
        )
    snapshot = {
        "phase": phase,
        "route_count": len(rows),
        "rows": sorted(rows, key=lambda r: (r["path"], r["methods"], r["endpoint"])),
        "permissions": permission_registry.list_all(),
        "modules": permission_registry.list_modules(),
        "roles": {r.value: ROLE_HIERARCHY[r] for r in Role},
        "aliases": {k: v.value for k, v in ROLE_ALIASES.items()},
        "loader_modules": module_loader.list_modules(),
    }
    save_json(out / f"runtime-{phase}.json", snapshot)
    return snapshot


def runtime_inventory(root: Path, out: Path, lifespan: bool) -> dict[str, Any]:
    if lifespan:
        url = os.environ.get("DATABASE_URL", "")
        parts = urlsplit(url.replace("postgresql+asyncpg://", "postgresql://"))
        if not parts.path.lstrip("/").startswith("n9_access_"):
            raise SystemExit(
                "Refusing lifespan: DATABASE_URL must select a disposable n9_access_* database"
            )
        if os.environ.get("N9_ACCESS_AUDIT_DISPOSABLE") != "1":
            raise SystemExit("Refusing lifespan without N9_ACCESS_AUDIT_DISPOSABLE=1")
        if os.environ.get("SEED_DEMO") != "false":
            raise SystemExit("Refusing lifespan unless SEED_DEMO=false")
    sys.path.insert(0, str(root / "backend"))
    from app.main import create_app

    app = create_app()
    before = runtime_snapshot(app, out, "before-startup")
    if not lifespan:
        return {
            "before": before["route_count"],
            "complete": False,
            "reason": "module and alias routes mount during lifespan; no live DB used",
        }

    async def boot() -> dict[str, Any]:
        async with app.router.lifespan_context(app):
            after = runtime_snapshot(app, out, "after-startup")
            return {
                "before": before["route_count"],
                "after": after["route_count"],
                "permissions": len(after["permissions"]),
                "modules": len(after["loader_modules"]),
                "complete": True,
            }

    return asyncio.run(boot())


def registry_probe(root: Path, out: Path) -> dict[str, Any]:
    """Observe native registry mutation isolation in fresh subprocesses; no DB."""
    source = """import json
from app.core.permissions import permission_registry as r, Role, _resolve_role
from app.modules.boq.permissions import register_boq_permissions
register_boq_permissions()
original=r.list_all()
if MODE=='mutate':r.set_min_role('boq.update',Role.MANAGER)
print(json.dumps({'original':original,'current':r.list_all(),'viewer_allowed':r.role_has_permission('viewer','boq.update'),'admin_unknown':r.role_has_permission('admin','not.registered'),'admin_aliases':{a:str(_resolve_role(a)) for a in ['admin','owner','superuser']}}))
"""
    env = dict(
        os.environ, PYTHONPATH=str(root / "backend"), PYTHONDONTWRITEBYTECODE="1"
    )
    results = []
    for mode in ("mutate", "fresh", "fresh"):
        command = [sys.executable, "-c", "MODE=" + repr(mode) + "\n" + source]
        proc = subprocess.run(
            command, env=env, text=True, capture_output=True, check=True
        )
        results.append(
            {"mode": mode, "exit": proc.returncode, "result": json.loads(proc.stdout)}
        )
    assert not results[0]["result"]["viewer_allowed"]
    assert all(r["result"]["viewer_allowed"] for r in results[1:])
    result = {
        "workers": results,
        "verdict": "native registry changes are process-local and not restored in fresh workers",
        "limits": "actual native PermissionRegistry in disposable Python processes; not a multiworker HTTP/matrix transaction test",
    }
    save_json(out / "registry-worker-probe.json", result)
    return result


def derive_runtime_maps(root: Path, out: Path) -> dict[str, Any]:
    """Export facts and candidate semantics; never marks a route managed-safe."""
    snapshot = json.loads((out / "runtime-after-startup.json").read_text())
    ast_data = json.loads((out.parent / "T02" / "ast-inventory.json").read_text())
    permissions = snapshot["permissions"]
    ownership = {}
    for module, keys in snapshot["modules"].items():
        for key in keys:
            ownership.setdefault(key, []).append(module)
    # Key-action vocabulary is explicit and unrelated to HTTP verbs. These are
    # audit candidates, not policy grants; all require exact adapter tests.
    levels = {
        "read": "VIEW",
        "list": "VIEW",
        "view": "VIEW",
        "search": "VIEW",
        "export": "VIEW",
        "create": "EDIT",
        "update": "EDIT",
        "edit": "EDIT",
        "import": "EDIT",
        "delete": "FULL",
        "approve": "FULL",
        "reject": "FULL",
        "decide": "FULL",
        "branch_merge": "FULL",
    }
    rows = []
    for key, base in permissions.items():
        action = key.rsplit(".", 1)[-1]
        protected = base == "admin"
        rows.append(
            {
                "permission_key": key,
                "minimum_native_role": base,
                "registered_modules": ownership.get(key, []),
                "key_action": action,
                "candidate_cap_level": "NATIVE_ADMIN_ONLY"
                if protected
                else levels.get(action, "UNCLASSIFIED"),
                "status": "NATIVE_ADMIN_ONLY_NOT_DELEGATABLE"
                if protected
                else "CANDIDATE_REQUIRES_ADAPTER_TEST"
                if action in levels
                else "BLOCKED_UNKNOWN_SEMANTICS",
                "test": "AUTH-01/03/18/24/28",
            }
        )
    save_json(out / "permission-semantics.json", rows)
    with (out / "permission-semantics.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    application_declared = {
        (
            r["source"].removeprefix("backend/").removesuffix(".py").replace("/", ".")
            + "."
            + r["symbol"]
        )
        for r in ast_data["routes"]
        if "/tests/" not in r["source"]
    }
    comparison = []
    runtime_symbols = set()
    missing_keys = {}
    for row in snapshot["rows"]:
        normalized_endpoint = row["endpoint"].replace(".<locals>.", ".")
        runtime_symbols.add(normalized_endpoint)
        keys = [
            d["constraints"]["permission"]
            for d in row["dependencies"]
            if "permission" in d["constraints"]
        ]
        missing = sorted(set(keys) - set(permissions))
        for key in missing:
            missing_keys.setdefault(key, []).append(row["path"])
        comparison.append(
            {
                "path": row["path"],
                "methods": row["methods"],
                "endpoint": row["endpoint"],
                "source_declaration_found": normalized_endpoint in application_declared,
                "dependency_permission_keys": keys,
                "unregistered_dependency_keys": missing,
                "managed_status": "BLOCKED_PENDING_CLASSIFICATION_AND_ENFORCEMENT",
            }
        )
    save_json(
        out / "source-runtime-comparison.json",
        {
            "route_rows": comparison,
            "source_declarations_not_mounted": sorted(
                application_declared - runtime_symbols
            ),
            "runtime_endpoints_without_source_route_decorator": sorted(
                runtime_symbols - application_declared
            ),
            "unregistered_dependency_permissions": missing_keys,
        },
    )
    with (out / "route-coverage.csv").open("w", newline="") as f:
        fields = [
            "path",
            "methods",
            "endpoint",
            "native_gate",
            "subject",
            "resource",
            "desired_policy",
            "test",
            "status",
        ]
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for r, c in zip(snapshot["rows"], comparison):
            writer.writerow(
                {
                    "path": r["path"],
                    "methods": "|".join(r["methods"]),
                    "endpoint": r["endpoint"],
                    "native_gate": json.dumps(r["dependencies"]),
                    "subject": "hydrate verified DB subject; never token-only",
                    "resource": "exact authoritative adapter required",
                    "desired_policy": "native AND same-grant overlay; unknown denied",
                    "test": "AUTH-02/06/17/18/20; route adapter tests pending",
                    "status": c["managed_status"],
                }
            )
    summary = {
        "runtime_routes": len(snapshot["rows"]),
        "unique_runtime_endpoints": len(runtime_symbols),
        "source_route_symbols": len(application_declared),
        "registered_permissions": len(permissions),
        "registered_modules": len(snapshot["modules"]),
        "unregistered_dependency_key_count": len(missing_keys),
        "source_symbols_not_mounted": len(application_declared - runtime_symbols),
        "runtime_without_source_decorator": len(runtime_symbols - application_declared),
        "semantics_candidates": sum(
            r["status"] == "CANDIDATE_REQUIRES_ADAPTER_TEST" for r in rows
        ),
        "unknown_semantics_blocked": sum(
            r["status"] == "BLOCKED_UNKNOWN_SEMANTICS" for r in rows
        ),
        "protected_native_only": sum(
            r["status"] == "NATIVE_ADMIN_ONLY_NOT_DELEGATABLE" for r in rows
        ),
        "rollout_allowed": False,
    }
    save_json(out / "summary.json", summary)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path, default=Path(__file__).resolve().parents[2]
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--runtime", action="store_true")
    parser.add_argument("--derive-maps", action="store_true")
    parser.add_argument("--registry-probe", action="store_true")
    parser.add_argument("--lifespan", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    if args.derive_maps:
        result = derive_runtime_maps(root, args.output)
    elif args.registry_probe:
        result = registry_probe(root, args.output)
    else:
        result = (
            runtime_inventory(root, args.output, args.lifespan)
            if args.runtime
            else ast_inventory(root, args.output)
        )
    print(json.dumps(result, indent=2, default=str))
    if (
        not (args.runtime or args.derive_maps or args.registry_probe)
        and result["parse_errors"]
    ):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
