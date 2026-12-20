"""Real PostgreSQL metadata/migration parity and deny-safe rollback checks."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy.engine import make_url

from app.modules.projects.models import Project
from app.modules.users.models import User
from tests._pg import isolated_database_url, isolated_engine

BACKEND = Path(__file__).resolve().parents[2]
TABLES = [
    "oe_n9_access_profile",
    "oe_n9_access_profile_permission",
    "oe_n9_access_profile_module",
    "oe_n9_access_group",
    "oe_n9_access_group_profile",
    "oe_n9_access_group_member",
    "oe_n9_access_user_policy",
    "oe_n9_access_policy_revision",
]
NAMESPACE = "b92377f7-9585-43de-9102-bd852a744972"
OTHER_NAMESPACE = "1fad82eb-f147-418c-ab1b-cf1e586fda67"


def revision():
    path = BACKEND / "alembic/versions/n9ac01_bounded_profiles.py"
    if not path.exists():
        pytest.fail("T10 additive N9 policy migration is not implemented")
    spec = importlib.util.spec_from_file_location("n9ac01_bounded_profiles", path)
    assert spec and spec.loader
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def migrate(connection, operation):
    with Operations.context(MigrationContext.configure(connection)):
        operation()


def p1_revision():
    path = BACKEND / "alembic/versions/n9ac02_scope_overrides.py"
    spec = importlib.util.spec_from_file_location("n9ac02_scope_overrides", path)
    assert spec and spec.loader
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def catalog(connection):
    inspector = sa.inspect(connection)
    present = set(inspector.get_table_names())
    result = {}
    for table in TABLES:
        if table not in present:
            continue
        result[table] = {
            "columns": {
                c["name"]: [str(c["type"]), c["nullable"], c.get("default")] for c in inspector.get_columns(table)
            },
            "pk": inspector.get_pk_constraint(table),
            "checks": sorted([[c["name"], c["sqltext"]] for c in inspector.get_check_constraints(table)]),
            "unique": sorted([[c["name"], c["column_names"]] for c in inspector.get_unique_constraints(table)]),
            "fks": sorted(
                [
                    [c["name"], c["constrained_columns"], c["referred_table"], c["referred_columns"], c["options"]]
                    for c in inspector.get_foreign_keys(table)
                ]
            ),
            "indexes": sorted([[c["name"], c["column_names"], c["unique"]] for c in inspector.get_indexes(table)]),
        }
    return result


def evidence(name, value):
    target = os.environ.get("N9_ACCESS_TEST_EVIDENCE_DIR")
    if target:
        path = Path(target)
        path.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(json.dumps(value, indent=2, default=str) + "\n")


async def native_rows(connection):
    user, project = str(uuid4()), str(uuid4())
    await connection.execute(
        User.__table__.insert().values(
            id=user, email=f"n9-migration-{user}@example.test", full_name="Fixture", hashed_password="x", role="manager"
        ),
    )
    await connection.execute(
        Project.__table__.insert().values(id=project, name="Preserved project", owner_id=user),
    )
    return user, project


async def drop_policy_tables(connection):
    await connection.run_sync(migrate, p1_revision().downgrade)
    for table in reversed(TABLES):
        await connection.execute(sa.text(f"DROP TABLE IF EXISTS {table}"))


def cli_upgrade(url, name):
    parsed = make_url(url)
    assert parsed.database and parsed.database.startswith("oe_test_")
    env = os.environ.copy()
    for key in list(env):
        if key.startswith("OE_DB_") or key == "OE_DATABASE_URL":
            env.pop(key, None)
    env["DATABASE_URL"] = parsed.render_as_string(hide_password=False)
    env["DATABASE_SYNC_URL"] = parsed.set(drivername="postgresql").render_as_string(hide_password=False)
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(BACKEND / "alembic.ini"), "upgrade", "head"],
        cwd=BACKEND,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=240,
        check=False,
    )
    evidence(name, {"exit": result.returncode, "output": result.stdout})
    assert result.returncode == 0, result.stdout


@pytest.mark.asyncio
async def test_frozen_upgrade_matches_metadata_and_is_idempotent_preserving_native_rows():
    migration = revision()
    assert migration.revision == "n9ac01_bounded_profiles"
    assert migration.down_revision == "vits04_evm_period_close"
    async with isolated_engine() as engine:
        async with engine.begin() as connection:
            await connection.run_sync(migrate, p1_revision().downgrade)
            expected = await connection.run_sync(catalog)
            assert set(expected) == set(TABLES)
            evidence("metadata-required-schema.json", expected)
            user, project = await native_rows(connection)
            before_native = [
                (
                    await connection.execute(sa.text("SELECT id,role FROM oe_users_user WHERE id=:id"), dict(id=user))
                ).all(),
                (
                    await connection.execute(
                        sa.text("SELECT id,name,owner_id FROM oe_projects_project WHERE id=:id"), dict(id=project)
                    )
                ).all(),
            ]
            await drop_policy_tables(connection)
            await connection.run_sync(migrate, migration.upgrade)
            actual = await connection.run_sync(catalog)
            assert actual == expected
            await connection.run_sync(migrate, migration.upgrade)
            assert await connection.run_sync(catalog) == actual
            after_native = [
                (
                    await connection.execute(sa.text("SELECT id,role FROM oe_users_user WHERE id=:id"), dict(id=user))
                ).all(),
                (
                    await connection.execute(
                        sa.text("SELECT id,name,owner_id FROM oe_projects_project WHERE id=:id"), dict(id=project)
                    )
                ).all(),
            ]
            assert after_native == before_native
            evidence(
                "catalog-parity.json",
                {"metadata": expected, "migration": actual, "equal": True, "native_rows_preserved": True},
            )


@pytest.mark.asyncio
async def test_upgrade_over_metadata_and_empty_downgrade_round_trip():
    migration = revision()
    async with isolated_engine() as engine:
        async with engine.begin() as connection:
            await connection.run_sync(migrate, p1_revision().downgrade)
            expected = await connection.run_sync(catalog)
            await connection.run_sync(migrate, migration.upgrade)
            assert await connection.run_sync(catalog) == expected
            await connection.run_sync(migrate, migration.downgrade)
            assert await connection.run_sync(catalog) == {}
            await connection.run_sync(migrate, migration.downgrade)
            await connection.run_sync(migrate, migration.upgrade)
            assert await connection.run_sync(catalog) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["metadata", "migration"])
async def test_actual_postgres_rejects_admin_cross_namespace_and_duplicate_relations(path):
    migration = revision()
    async with isolated_engine() as engine:
        async with engine.begin() as connection:
            if path == "migration":
                await drop_policy_tables(connection)
                await connection.run_sync(migrate, migration.upgrade)
            user, _ = await native_rows(connection)
            profile, group = str(uuid4()), str(uuid4())
            await connection.execute(
                sa.text(
                    "INSERT INTO oe_n9_access_profile(id,tenant_id,name,base_role,created_by,updated_by) VALUES(:id,:ns,'QS','editor',:user,:user)"
                ),
                dict(id=profile, ns=NAMESPACE, user=user),
            )
            await connection.execute(
                sa.text(
                    "INSERT INTO oe_n9_access_group(id,tenant_id,name,scope_mode) VALUES(:id,:ns,'QS','PROJECT_SET')"
                ),
                dict(id=group, ns=NAMESPACE),
            )
            await connection.execute(
                sa.text(
                    "INSERT INTO oe_n9_access_group_profile(id,tenant_id,group_id,profile_id) VALUES(:id,:ns,:group,:profile)"
                ),
                dict(id=str(uuid4()), ns=NAMESPACE, group=group, profile=profile),
            )
            invalid = [
                (
                    "INSERT INTO oe_n9_access_profile(id,tenant_id,name,base_role,created_by,updated_by) VALUES(:id,:ns,'Forbidden','admin',:user,:user)",
                    dict(id=str(uuid4()), ns=NAMESPACE, user=user),
                ),
                (
                    "INSERT INTO oe_n9_access_group_profile(id,tenant_id,group_id,profile_id) VALUES(:id,:ns,:group,:profile)",
                    dict(id=str(uuid4()), ns=OTHER_NAMESPACE, group=group, profile=profile),
                ),
                (
                    "INSERT INTO oe_n9_access_group_profile(id,tenant_id,group_id,profile_id) VALUES(:id,:ns,:group,:profile)",
                    dict(id=str(uuid4()), ns=NAMESPACE, group=group, profile=profile),
                ),
                (
                    "INSERT INTO oe_n9_access_profile_module(id,tenant_id,profile_id,module_key,access_level) VALUES(:id,:ns,:profile,'boq','WRITE')",
                    dict(id=str(uuid4()), ns=NAMESPACE, profile=profile),
                ),
            ]
            for sql, values in invalid:
                with pytest.raises(sa.exc.IntegrityError):
                    async with connection.begin_nested():
                        await connection.execute(sa.text(sql), values)


@pytest.mark.asyncio
async def test_downgrade_refuses_any_managed_subject_before_removing_tables_or_data():
    migration = revision()
    async with isolated_engine() as engine:
        async with engine.begin() as connection:
            user, _ = await native_rows(connection)
            await connection.execute(
                sa.text(
                    "INSERT INTO oe_n9_access_user_policy(id,tenant_id,user_id,mode) VALUES(:id,:ns,:user,'MANAGED')"
                ),
                dict(id=str(uuid4()), ns=OTHER_NAMESPACE, user=user),
            )
            expected = await connection.run_sync(catalog)
            with pytest.raises(RuntimeError, match="Managed"):
                async with connection.begin_nested():
                    await connection.run_sync(migrate, migration.downgrade)
            assert await connection.run_sync(catalog) == expected
            assert (
                await connection.scalar(sa.text("SELECT count(*) FROM oe_n9_access_user_policy WHERE mode='MANAGED'"))
                == 1
            )


def test_actual_alembic_fresh_bootstrap_creates_constraints_and_stamps_new_head():
    revision()
    with isolated_database_url() as url:
        parsed = make_url(url)
        assert parsed.database and parsed.database.startswith("oe_test_")
        engine = sa.create_engine(parsed.set(drivername="postgresql"))
        try:
            with engine.begin() as connection:
                expected = catalog(connection)
                connection.exec_driver_sql("DROP SCHEMA public CASCADE")
                connection.exec_driver_sql("CREATE SCHEMA public")
            cli_upgrade(url, "alembic-fresh-output.json")
            with engine.connect() as connection:
                assert catalog(connection) == expected
                assert connection.execute(sa.text("SELECT version_num FROM alembic_version")).scalars().all() == [
                    "n9ac03_registry_state"
                ]
            evidence("alembic-fresh-verdict.json", {"catalog_equal": True, "head": "n9ac03_registry_state"})
        finally:
            engine.dispose()


def test_actual_alembic_existing_head_upgrade_preserves_native_data_and_catalog():
    revision()
    with isolated_database_url() as url:
        parsed = make_url(url)
        assert parsed.database and parsed.database.startswith("oe_test_")
        engine = sa.create_engine(parsed.set(drivername="postgresql"))
        user = str(uuid4())
        try:
            with engine.begin() as connection:
                expected = catalog(connection)
                migrate(connection, p1_revision().downgrade)
                for table in reversed(TABLES):
                    connection.exec_driver_sql(f"DROP TABLE {table}")
                connection.execute(
                    User.__table__.insert().values(
                        id=user,
                        email=f"prior-{user}@example.test",
                        full_name="Old user",
                        hashed_password="x",
                        role="manager",
                    ),
                )
                config = Config(str(BACKEND / "alembic.ini"))
                MigrationContext.configure(connection).stamp(
                    ScriptDirectory.from_config(config), "vits04_evm_period_close"
                )
            cli_upgrade(url, "alembic-existing-output.json")
            with engine.connect() as connection:
                assert catalog(connection) == expected
                assert (
                    connection.scalar(sa.text("SELECT role FROM oe_users_user WHERE id=:id"), dict(id=user))
                    == "manager"
                )
                assert connection.execute(sa.text("SELECT version_num FROM alembic_version")).scalars().all() == [
                    "n9ac03_registry_state"
                ]
            evidence(
                "alembic-existing-verdict.json",
                {"catalog_equal": True, "native_user_preserved": True, "head": "n9ac03_registry_state"},
            )
        finally:
            engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("drift", ["missing_check", "wrong_column"])
async def test_upgrade_rejects_existing_policy_schema_drift(drift):
    migration = revision()
    async with isolated_engine() as engine:
        async with engine.begin() as connection:
            if drift == "missing_check":
                await connection.exec_driver_sql(
                    "ALTER TABLE oe_n9_access_profile DROP CONSTRAINT ck_oe_n9_access_profile_ck_n9_profile_base_role"
                )
            else:
                await connection.exec_driver_sql(
                    "ALTER TABLE oe_n9_access_profile ALTER COLUMN base_role TYPE VARCHAR(255)"
                )
            with pytest.raises(RuntimeError, match="schema"):
                async with connection.begin_nested():
                    await connection.run_sync(migrate, migration.upgrade)


def test_downgrade_waits_for_inflight_managed_enrollment_and_then_refuses():
    migration = revision()
    with isolated_database_url() as url:
        parsed = make_url(url)
        assert parsed.database and parsed.database.startswith("oe_test_")
        engine = sa.create_engine(parsed.set(drivername="postgresql"))
        user = str(uuid4())
        try:
            with engine.begin() as connection:
                connection.execute(
                    User.__table__.insert().values(
                        id=user,
                        email=f"race-{user}@example.test",
                        full_name="Fixture",
                        hashed_password="x",
                        role="manager",
                    )
                )
            started = Queue()

            def downgrade():
                try:
                    with engine.begin() as connection:
                        started.put(connection.scalar(sa.text("SELECT pg_backend_pid()")))
                        migrate(connection, migration.downgrade)
                    return "dropped"
                except RuntimeError as exc:
                    return str(exc)

            with engine.connect() as writer, ThreadPoolExecutor(max_workers=1) as pool:
                transaction = writer.begin()
                writer.execute(
                    sa.text(
                        "INSERT INTO oe_n9_access_user_policy(id,tenant_id,user_id,mode) VALUES(:id,:ns,:user,'MANAGED')"
                    ),
                    dict(id=str(uuid4()), ns=OTHER_NAMESPACE, user=user),
                )
                future = pool.submit(downgrade)
                pid = started.get(timeout=10)
                try:
                    deadline = time.monotonic() + 15
                    with engine.connect() as monitor:
                        while time.monotonic() < deadline:
                            waiting = monitor.scalar(
                                sa.text("SELECT wait_event_type FROM pg_stat_activity WHERE pid=:pid"), dict(pid=pid)
                            )
                            monitor.rollback()
                            if waiting == "Lock":
                                break
                            time.sleep(0.02)
                        else:
                            pytest.fail("downgrade did not wait for the owned concurrent enrollment transaction")
                finally:
                    transaction.commit()
                outcome = future.result(timeout=15)
            assert "Managed" in outcome, outcome
            with engine.connect() as connection:
                assert set(catalog(connection)) == set(TABLES)
                assert (
                    connection.scalar(sa.text("SELECT count(*) FROM oe_n9_access_user_policy WHERE mode='MANAGED'"))
                    == 1
                )
            evidence(
                "rollback-race-verdict.json",
                {"waited_for_owned_writer": True, "managed_retained": True, "tables_retained": True},
            )
        finally:
            engine.dispose()
