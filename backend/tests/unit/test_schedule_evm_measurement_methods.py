from datetime import date
from decimal import Decimal

from app.modules.schedule.evm_math import EvmCostRow, EvmMilestone, compute_evm_summary


def test_procurement_milestones_only_earn_on_dated_completion():
    row = EvmCostRow(
        "2026-01-01",
        "2026-01-30",
        Decimal("600"),
        Decimal("220"),
        "90",
        method="milestone",
        milestones=(
            EvmMilestone(Decimal("30"), date(2026, 1, 8), date(2026, 1, 12)),
            EvmMilestone(Decimal("70"), date(2026, 1, 25), None),
        ),
    )
    early = compute_evm_summary([row], date(2026, 1, 10))
    assert (early.planned_value, early.earned_value) == (Decimal("180"), Decimal("0"))
    current = compute_evm_summary([row], date(2026, 1, 20))
    assert (current.planned_value, current.earned_value) == (Decimal("180"), Decimal("180"))
    assert current.spi == 1


def test_zero_hundred_credits_at_finish_and_never_from_manual_progress():
    row = EvmCostRow(
        "2026-01-01",
        "2026-01-10",
        Decimal("400"),
        None,
        "100",
        method="zero_hundred",
        completed_on=date(2026, 1, 12),
    )
    assert compute_evm_summary([row], date(2026, 1, 9)).planned_value == 0
    late = compute_evm_summary([row], date(2026, 1, 10))
    assert late.planned_value == 400
    assert late.earned_value == 0
    assert compute_evm_summary([row], date(2026, 1, 12)).earned_value == 400
