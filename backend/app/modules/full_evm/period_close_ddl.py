"""PostgreSQL guards for Full EVM period closure."""

from sqlalchemy import text
from sqlalchemy.engine import Connection

_CLOSE_GUARD = "full_evm_period_close_guard"
_MEASURE_GUARD = "full_evm_period_close_measure_guard"

_CLOSE_FUNCTION = f"""
CREATE OR REPLACE FUNCTION {_CLOSE_GUARD}() RETURNS trigger AS $$
DECLARE
    baseline oe_full_evm_baseline%ROWTYPE;
    measure oe_full_evm_measure%ROWTYPE;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Full EVM period close records cannot be deleted' USING ERRCODE = '23514';
    END IF;

    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'submitted' THEN
            RAISE EXCEPTION 'A Full EVM period close must start as submitted' USING ERRCODE = '23514';
        END IF;
        IF NEW.ac_reference !~ '[^[:space:]]' THEN
            RAISE EXCEPTION 'Actual cost source reference is required' USING ERRCODE = '23514';
        END IF;
        IF NEW.data_date > (statement_timestamp() AT TIME ZONE 'UTC')::date THEN
            RAISE EXCEPTION 'A future Full EVM data date cannot be closed' USING ERRCODE = '23514';
        END IF;
        SELECT * INTO baseline FROM oe_full_evm_baseline
        WHERE id = NEW.baseline_id FOR NO KEY UPDATE;
        IF NOT FOUND OR baseline.project_id <> NEW.project_id OR baseline.status <> 'approved'
            OR baseline.name IS DISTINCT FROM NEW.baseline_name THEN
            RAISE EXCEPTION 'Full EVM period close must use the approved project baseline' USING ERRCODE = '23514';
        END IF;

        SELECT * INTO measure FROM oe_full_evm_measure
        WHERE id = NEW.measure_id FOR NO KEY UPDATE;
        IF NOT FOUND OR measure.validation_status NOT IN ('passed', 'warnings', 'info')
            OR ROW(measure.project_id, measure.baseline_id, measure.data_date, measure.currency,
                measure.source, measure.pv, measure.ev, measure.ac, measure.bac, measure.spi, measure.cpi)
            IS DISTINCT FROM ROW(NEW.project_id, NEW.baseline_id, NEW.data_date, NEW.currency,
                NEW.source, NEW.pv, NEW.ev, NEW.ac, NEW.bac, NEW.spi, NEW.cpi) THEN
            RAISE EXCEPTION 'Full EVM period close must match its source measurement' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;

    IF OLD.status <> 'submitted' OR NEW.status NOT IN ('closed', 'rejected') THEN
        RAISE EXCEPTION 'Only a submitted Full EVM period close can be decided' USING ERRCODE = '23514';
    END IF;
    IF NEW.status = 'rejected' AND NEW.rejection_reason !~ '[^[:space:]]' THEN
        RAISE EXCEPTION 'A rejection reason is required' USING ERRCODE = '23514';
    END IF;
    IF NEW.status = 'closed' THEN
        SELECT * INTO baseline FROM oe_full_evm_baseline
        WHERE id = OLD.baseline_id FOR NO KEY UPDATE;
        IF NOT FOUND OR baseline.status <> 'approved' THEN
            RAISE EXCEPTION 'The Full EVM period baseline is no longer approved' USING ERRCODE = '23514';
        END IF;
    END IF;
    IF ROW(OLD.id, OLD.created_at, OLD.measure_id, OLD.baseline_id, OLD.project_id, OLD.data_date,
            OLD.baseline_name, OLD.currency, OLD.source, OLD.ac_reference, OLD.pv, OLD.ev, OLD.ac, OLD.bac,
            OLD.spi, OLD.cpi, OLD.requested_by, OLD.requested_at)
        IS DISTINCT FROM ROW(NEW.id, NEW.created_at, NEW.measure_id, NEW.baseline_id, NEW.project_id, NEW.data_date,
            NEW.baseline_name, NEW.currency, NEW.source, NEW.ac_reference, NEW.pv, NEW.ev, NEW.ac, NEW.bac,
            NEW.spi, NEW.cpi, NEW.requested_by, NEW.requested_at) THEN
        RAISE EXCEPTION 'Full EVM period close evidence is immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

_MEASURE_FUNCTION = f"""
CREATE OR REPLACE FUNCTION {_MEASURE_GUARD}() RETURNS trigger AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM oe_full_evm_period_close
        WHERE measure_id = OLD.id AND status IN ('submitted', 'closed')) THEN
        RAISE EXCEPTION 'Measurement is pinned by a Full EVM period close' USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""


def install_period_close_guards(connection: Connection) -> None:
    if connection.dialect.name != "postgresql":
        return
    for table, guard, function, events in (
        ("oe_full_evm_period_close", _CLOSE_GUARD, _CLOSE_FUNCTION, "INSERT OR UPDATE OR DELETE"),
        ("oe_full_evm_measure", _MEASURE_GUARD, _MEASURE_FUNCTION, "UPDATE OR DELETE"),
    ):
        connection.execute(text(function))
        connection.execute(text(f"DROP TRIGGER IF EXISTS {guard} ON {table}"))
        connection.execute(
            text(f"""
            CREATE TRIGGER {guard} BEFORE {events} ON {table}
            FOR EACH ROW EXECUTE FUNCTION {guard}()
        """)
        )


def remove_period_close_guards(connection: Connection) -> None:
    if connection.dialect.name != "postgresql":
        return
    connection.execute(text(f"DROP TRIGGER IF EXISTS {_MEASURE_GUARD} ON oe_full_evm_measure"))
    connection.execute(text(f"DROP TRIGGER IF EXISTS {_CLOSE_GUARD} ON oe_full_evm_period_close"))
    connection.execute(text(f"DROP FUNCTION IF EXISTS {_MEASURE_GUARD}()"))
    connection.execute(text(f"DROP FUNCTION IF EXISTS {_CLOSE_GUARD}()"))
