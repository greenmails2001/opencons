"""PostgreSQL guard for append-only EVM changes."""

from sqlalchemy import text
from sqlalchemy.engine import Connection

_TABLE = "oe_schedule_evm_change"
_GUARD = "schedule_evm_change_reject_update"


def install_evm_change_guard(connection: Connection) -> None:
    if connection.dialect.name != "postgresql":
        return
    connection.execute(
        text(f"""
        CREATE OR REPLACE FUNCTION {_GUARD}() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'Schedule EVM change events are append-only' USING ERRCODE = '23514';
        END;
        $$ LANGUAGE plpgsql
    """)
    )
    connection.execute(text(f"DROP TRIGGER IF EXISTS {_GUARD} ON {_TABLE}"))
    connection.execute(
        text(f"""
        CREATE TRIGGER {_GUARD} BEFORE UPDATE ON {_TABLE}
        FOR EACH ROW EXECUTE FUNCTION {_GUARD}()
    """)
    )


def remove_evm_change_guard_function(connection: Connection) -> None:
    if connection.dialect.name == "postgresql":
        connection.execute(text(f"DROP FUNCTION IF EXISTS {_GUARD}()"))
