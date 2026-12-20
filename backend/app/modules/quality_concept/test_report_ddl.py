# DDC-CWICR-OE: DataDrivenConstruction - OpenConstructionERP
# Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
"""PostgreSQL invariants for ITS commissioning report revisions."""

from sqlalchemy import text
from sqlalchemy.engine import Connection

_REPORT = "oe_qconcept_stage_test_report"

_WORKFLOW_GUARD = """
CREATE OR REPLACE FUNCTION opencons_guard_stage_test_report() RETURNS trigger AS $$
DECLARE
    predecessor oe_qconcept_stage_test_report%ROWTYPE;
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.state <> 'draft' OR NEW.verdict IS NOT NULL OR NEW.ncr_id IS NOT NULL
            OR NEW.reviewed_by IS NOT NULL OR NEW.approved_by IS NOT NULL THEN
            RAISE EXCEPTION 'test reports must start as drafts' USING ERRCODE = '23514';
        END IF;
        IF NEW.supersedes_id IS NULL THEN
            IF NEW.revision_no <> 1 THEN
                RAISE EXCEPTION 'the initial report must be revision 1' USING ERRCODE = '23514';
            END IF;
        ELSE
            SELECT * INTO predecessor FROM oe_qconcept_stage_test_report
                WHERE id = NEW.supersedes_id FOR UPDATE;
            IF NOT FOUND OR predecessor.stage_progress_id <> NEW.stage_progress_id
                OR predecessor.revision_no + 1 <> NEW.revision_no
                OR NOT (predecessor.state = 'approved' OR (
                    predecessor.state = 'reviewed' AND predecessor.verdict = 'failed'
                )) THEN
                RAISE EXCEPTION 'invalid predecessor for test report revision' USING ERRCODE = '23514';
            END IF;
        END IF;
        RETURN NEW;
    ELSIF TG_OP = 'DELETE' THEN
        IF OLD.state <> 'draft' OR OLD.revision_no <> 1 THEN
            RAISE EXCEPTION 'this test report cannot be deleted' USING ERRCODE = '23514';
        END IF;
        RETURN OLD;
    END IF;

    IF ROW(NEW.id, NEW.stage_progress_id, NEW.revision_no, NEW.supersedes_id,
            NEW.equipment_type, NEW.criteria, NEW.created_by, NEW.created_at)
        IS DISTINCT FROM ROW(OLD.id, OLD.stage_progress_id, OLD.revision_no, OLD.supersedes_id,
            OLD.equipment_type, OLD.criteria, OLD.created_by, OLD.created_at) THEN
        RAISE EXCEPTION 'test report identity or criteria are immutable' USING ERRCODE = '23514';
    END IF;
    IF OLD.state = 'draft' THEN
        IF NEW.state = 'draft' AND NEW.verdict IS NULL AND NEW.ncr_id IS NULL
            AND NEW.reviewed_by IS NULL AND NEW.approved_by IS NULL THEN
            RETURN NEW;
        END IF;
        IF NEW.state = 'submitted' AND NEW.verdict IS NOT NULL
            AND (NEW.verdict = 'failed') = (NEW.ncr_id IS NOT NULL)
            AND NEW.measurements = OLD.measurements
            AND NEW.reviewed_by IS NULL AND NEW.approved_by IS NULL THEN
            RETURN NEW;
        END IF;
    END IF;

    IF ROW(NEW.measurements, NEW.verdict, NEW.ncr_id) IS NOT DISTINCT FROM
        ROW(OLD.measurements, OLD.verdict, OLD.ncr_id) THEN
        IF OLD.state = 'submitted' AND NEW.state = 'reviewed'
            AND NEW.reviewed_by IS NOT NULL AND NEW.approved_by IS NULL THEN
            RETURN NEW;
        END IF;
        IF OLD.state = 'reviewed' AND NEW.state = 'approved'
            AND OLD.verdict = 'passed' AND NEW.approved_by IS NOT NULL
            AND NEW.reviewed_by IS NOT DISTINCT FROM OLD.reviewed_by THEN
            RETURN NEW;
        END IF;
        IF (OLD.state = 'approved' OR (OLD.state = 'reviewed' AND OLD.verdict = 'failed'))
            AND NEW.state = 'superseded'
            AND NEW.reviewed_by IS NOT DISTINCT FROM OLD.reviewed_by
            AND NEW.approved_by IS NOT DISTINCT FROM OLD.approved_by
            AND EXISTS (SELECT 1 FROM oe_qconcept_stage_test_report WHERE supersedes_id = OLD.id)
            THEN
            RETURN NEW;
        END IF;
    END IF;
    RAISE EXCEPTION 'test report transition or edit is not allowed' USING ERRCODE = '23514';
END;
$$ LANGUAGE plpgsql
"""

_SUPERSEDE = """
CREATE OR REPLACE FUNCTION opencons_supersede_stage_test_report() RETURNS trigger AS $$
BEGIN
    UPDATE oe_qconcept_stage_test_report
        SET state = 'superseded', updated_at = now()
        WHERE id = NEW.supersedes_id;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""


_TRIGGERS = {
    "guard_stage_test_report": (
        f"CREATE TRIGGER guard_stage_test_report BEFORE INSERT OR UPDATE OR DELETE ON {_REPORT} "
        "FOR EACH ROW EXECUTE FUNCTION opencons_guard_stage_test_report()"
    ),
    "supersede_stage_test_report": (
        f"CREATE TRIGGER supersede_stage_test_report AFTER INSERT ON {_REPORT} FOR EACH ROW "
        "WHEN (NEW.supersedes_id IS NOT NULL) EXECUTE FUNCTION opencons_supersede_stage_test_report()"
    ),
}


def install_test_report_guards(conn: Connection) -> None:
    """Install missing triggers on PostgreSQL after migrations or schema bootstrap."""
    if conn.dialect.name != "postgresql":
        return
    related = conn.execute(
        text(
            "SELECT tgname FROM pg_trigger WHERE NOT tgisinternal "
            "AND tgrelid = to_regclass(:table)"
        ),
        {"table": _REPORT},
    ).scalars()
    missing = _TRIGGERS.keys() - set(related)
    if not missing:
        return
    conn.execute(text(f"LOCK TABLE {_REPORT} IN SHARE ROW EXCLUSIVE MODE"))
    related = conn.execute(
        text(
            "SELECT tgname FROM pg_trigger WHERE NOT tgisinternal "
            "AND tgrelid = to_regclass(:table)"
        ),
        {"table": _REPORT},
    ).scalars()
    missing = _TRIGGERS.keys() - set(related)
    if not missing:
        return
    conn.execute(text(_WORKFLOW_GUARD))
    conn.execute(text(_SUPERSEDE))
    for name in sorted(missing):
        conn.execute(text(_TRIGGERS[name]))
