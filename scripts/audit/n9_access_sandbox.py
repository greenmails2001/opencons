#!/usr/bin/env python3
"""Run audit commands against an owned disposable PostgreSQL cluster only.

No serving container, private deployment env, or existing database is used.
The child inherits explicit test database/data paths; catalog capture reads
metadata only. All database and data files are removed when the command exits.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def catalog(url: str, target: Path) -> None:
    import psycopg2
    from sqlalchemy.engine import make_url

    parsed = make_url(url)
    if not parsed.database.startswith("n9_access_"):
        raise RuntimeError("Only an owned n9_access_ database may be inspected")
    queries = {
        "tables": "SELECT table_name FROM information_schema.tables WHERE table_schema='public' ORDER BY 1",
        "columns": "SELECT table_name,column_name,data_type,is_nullable FROM information_schema.columns WHERE table_schema='public' ORDER BY 1,ordinal_position",
        "constraints": "SELECT c.conname,c.contype,c.conrelid::regclass::text,pg_get_constraintdef(c.oid) FROM pg_constraint c JOIN pg_namespace n ON n.oid=c.connamespace WHERE n.nspname='public' ORDER BY 3,1",
        "indexes": "SELECT tablename,indexname,indexdef FROM pg_indexes WHERE schemaname='public' ORDER BY 1,2",
        "functions": "SELECT p.proname,p.prokind,pg_get_function_identity_arguments(p.oid) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public' ORDER BY 1,3",
        "triggers": "SELECT c.relname,t.tgname,pg_get_triggerdef(t.oid) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE NOT t.tgisinternal AND n.nspname='public' ORDER BY 1,2",
        "policies": "SELECT schemaname,tablename,policyname,permissive,roles,cmd,qual,with_check FROM pg_policies WHERE schemaname='public' ORDER BY 2,3",
        "views": "SELECT viewname,definition FROM pg_views WHERE schemaname='public' ORDER BY 1",
        "materialized_views": "SELECT matviewname,definition FROM pg_matviews WHERE schemaname='public' ORDER BY 1",
        "roles": "SELECT rolname,rolsuper,rolcanlogin,rolbypassrls FROM pg_roles ORDER BY 1",
        "dependencies": "SELECT d.classid::regclass::text,d.objid,d.refclassid::regclass::text,d.refobjid,d.deptype FROM pg_depend d JOIN pg_class c ON c.oid=d.objid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' ORDER BY 1,2,3,4",
        "rls": "SELECT relname,relrowsecurity,relforcerowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind='r' ORDER BY 1",
    }
    result = {"database": parsed.database, "owned_disposable": True}
    with psycopg2.connect(
        parsed.set(drivername="postgresql").render_as_string(hide_password=False)
    ) as conn:
        conn.set_session(readonly=True)
        with conn.cursor() as cur:
            for key, query in queries.items():
                cur.execute(query)
                result[key] = cur.fetchall()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, indent=2, default=str) + "\n")
    print("Catalog metadata:", {key: len(result[key]) for key in queries}, flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("a child audit/test command is required")
    repo = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(repo / "backend"))
    with tempfile.TemporaryDirectory(prefix="n9-access-sandbox-") as temporary:
        root = Path(temporary)
        os.environ.update(
            {
                "APP_ENV": "development",
                "APP_DEBUG": "false",
                "SEED_DEMO": "false",
                "OE_DATA_DIR": str(root / "data"),
                "OE_RUNTIME_MODULES_DIR": str(root / "modules"),
                "OE_TEST_FAST_STARTUP": "1",
                "OE_TEST_NULLPOOL": "1",
                "N9_ACCESS_AUDIT_DISPOSABLE": "1",
                "VECTOR_AUTO_BACKFILL": "false",
                "OE_BOOT_BACKGROUND": "0",
                "REDIS_URL": "",
            }
        )
        # Do not let any operator-provided URL or component env select another DB.
        for name in list(os.environ):
            if name.startswith("OE_DB_") or name in {
                "DATABASE_URL",
                "DATABASE_SYNC_URL",
                "OE_DATABASE_URL",
            }:
                os.environ.pop(name, None)
        from app.core import embedded_pg

        if not embedded_pg.boot(root / "cluster"):
            raise RuntimeError("Disposable embedded PostgreSQL failed to boot")
        try:
            import psycopg2
            from psycopg2 import sql
            from sqlalchemy.engine import make_url

            parsed = make_url(os.environ["DATABASE_SYNC_URL"])
            conn = psycopg2.connect(
                parsed.set(drivername="postgresql").render_as_string(
                    hide_password=False
                )
            )
            try:
                conn.autocommit = True
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("CREATE DATABASE {}").format(
                            sql.Identifier("n9_access_audit")
                        )
                    )
            finally:
                conn.close()
            os.environ["DATABASE_SYNC_URL"] = parsed.set(
                database="n9_access_audit"
            ).render_as_string(hide_password=False)
            os.environ["DATABASE_URL"] = parsed.set(
                drivername="postgresql+asyncpg", database="n9_access_audit"
            ).render_as_string(hide_password=False)
            print(
                "Owned disposable DB: n9_access_audit; no serving DB connected",
                flush=True,
            )
            child_env = os.environ.copy()
            child_home = root / "home"
            child_home.mkdir()
            child_env["HOME"] = str(child_home)
            result = subprocess.run(
                command, cwd=repo / "backend", env=child_env, check=False
            )
            if args.catalog:
                catalog(os.environ["DATABASE_SYNC_URL"], args.catalog.resolve())
            return result.returncode
        finally:
            embedded_pg.shutdown(force=True)


if __name__ == "__main__":
    raise SystemExit(main())
