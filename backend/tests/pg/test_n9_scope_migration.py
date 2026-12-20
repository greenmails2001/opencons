"""P1 schema created from P0 or native metadata stays equivalent."""

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from tests._pg import isolated_engine
from tests.pg.test_n9_access_control_migration import evidence, migrate, p1_revision, revision


def scope_catalog(connection):
    inspector = sa.inspect(connection)
    result = {}
    for name in ("oe_n9_access_group_profile", "oe_n9_access_group_scope", "oe_n9_access_group_override"):
        result[name] = {
            "columns": sorted(
                (c["name"], str(c["type"]), c["nullable"], c["default"]) for c in inspector.get_columns(name)
            ),
            "constraints": sorted(
                c["name"]
                for query in (
                    inspector.get_check_constraints,
                    inspector.get_foreign_keys,
                    inspector.get_unique_constraints,
                )
                for c in query(name)
            ),
            "indexes": sorted(
                (i["name"], i["unique"], i["column_names"], i["dialect_options"].get("postgresql_where") or "")
                for i in inspector.get_indexes(name)
            ),
        }
    return result


@pytest.mark.asyncio
async def test_scope_revision_matches_metadata_and_is_idempotent():
    migration = p1_revision()
    assert migration.down_revision == revision().revision
    async with isolated_engine() as engine, engine.begin() as connection:
        expected = await connection.run_sync(scope_catalog)
        evidence("p1-required-schema.json", await connection.run_sync(migration.scope_contract))
        await connection.run_sync(migrate, migration.downgrade)
        await connection.run_sync(migrate, migration.upgrade)
        assert await connection.run_sync(scope_catalog) == expected
        await connection.run_sync(migrate, migration.upgrade)
        assert await connection.run_sync(scope_catalog) == expected
        with pytest.raises(RuntimeError, match="schema drift"):  # noqa: PT012
            async with connection.begin_nested():
                await connection.execute(
                    sa.text(
                        "ALTER TABLE oe_n9_access_group_override "
                        "DROP CONSTRAINT ck_oe_n9_access_group_override_ck_n9_override_value"
                    )
                )
                await connection.run_sync(migrate, migration.upgrade)
        with pytest.raises(IntegrityError):
            async with connection.begin_nested():
                await connection.execute(
                    sa.text(
                        "INSERT INTO oe_n9_access_group_override "
                        "(id, tenant_id, group_id, kind, key, access_level) "
                        "VALUES (gen_random_uuid()::text, gen_random_uuid()::text, "
                        "gen_random_uuid()::text, 'MODULE_CAP', 'boq', NULL)"
                    )
                )
