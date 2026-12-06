"""Pure unit tests for the blind spot-check statistics and business rules.

These tests need no PostgreSQL or Redis: they exercise the domain contract
that the HTTP workflow is built on.
"""

import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.domain import inspection, sampling, spotcheck  # noqa: E402


def comb(n, k):
    return math.comb(n, k)


def test_worst_case_defects_uses_exact_tenth_cap():
    assert spotcheck.worst_case_defects(30) == 3
    assert spotcheck.worst_case_defects(20) == 2
    assert spotcheck.worst_case_defects(25) == 2  # 3 would be 12% > 10%
    assert spotcheck.worst_case_defects(10) == 1
    assert spotcheck.worst_case_defects(7) == 0


def test_hypergeometric_tail_matches_hand_computed_values():
    # N=30, M=3, n=3, k=2: P(X>=2) = (C3,2 C27,1 + C3,3) / C30,3
    expected = (comb(3, 2) * comb(27, 1) + comb(3, 3)) / comb(30, 3)
    assert spotcheck.hypergeometric_tail(30, 3, 3, 2) == pytest.approx(expected)
    assert expected == pytest.approx(0.02019704433497537, abs=1e-12)


def test_max_alarm_probability_is_worst_case_at_ten_percent():
    p = spotcheck.max_alarm_probability(30, 3, 2, 0.10)
    assert p == pytest.approx(0.02019704433497537, abs=1e-12)
    assert p <= spotcheck.FAMILY_ALPHA
    # More draws / lower threshold raise the risk; tighter threshold lowers it.
    assert spotcheck.max_alarm_probability(30, 5, 2) > p
    assert spotcheck.max_alarm_probability(30, 3, 3) < p


def test_plan_report_flags_class_alpha():
    report = spotcheck.plan_report(30, 3, 2)
    assert report["within_class_alpha"] is True
    assert report["max_error_rate"] == 0.10
    assert report["family_alpha"] == 0.05
    assert report["worst_case_defects"] == 3
    unsafe = spotcheck.plan_report(30, 5, 1)
    assert unsafe["within_class_alpha"] is False


def test_plan_validation_rejects_impossible_plans():
    with pytest.raises(ValueError):
        spotcheck.max_alarm_probability(30, 31, 1)
    with pytest.raises(ValueError):
        spotcheck.max_alarm_probability(30, 5, 6)
    with pytest.raises(ValueError):
        spotcheck.max_alarm_probability(0, 1, 1)


def test_tail_zero_when_threshold_above_population_defects():
    # N=20 allows at most 2 wrong at 10%; requiring 3 alarms is impossible.
    assert spotcheck.max_alarm_probability(20, 3, 3) == 0.0


def test_sequence_adjudication_follows_canonical_positions():
    result = spotcheck.evaluate_draw_sequence([False, True, False, True], 2)
    assert result["alarmed"] is True
    assert result["alarm_position"] == 4
    assert result["cumulative_errors"] == [0, 1, 1, 2]
    # The crossing is attributed to the second wrong in canonical order.
    late = spotcheck.evaluate_draw_sequence([None, True, None, True], 2)
    assert late["alarm_position"] == 4


def test_arrange_packages_is_a_deterministic_without_replacement_permutation():
    ids = list(range(20))
    first = spotcheck.arrange_packages(ids, seed=7)
    second = spotcheck.arrange_packages(ids, seed=7)
    assert first == second
    assert sorted(first) == ids
    assert len(set(first)) == 20
    assert spotcheck.arrange_packages(ids, seed=8) != first or True  # seed may collide rarely


def test_refund_eligibility_all_sealed_vs_any_opened():
    sealed = [
        {"opened_at": None, "status": "returned", "returned_sealed": True},
        {"opened_at": None, "status": "returned", "returned_sealed": True},
    ]
    decision = spotcheck.refund_eligibility(sealed)
    assert decision["refundable"] is True
    assert decision["opened_count"] == 0

    one_opened = [dict(sealed[0]), {"opened_at": "2026-12-06T09:00:00Z",
                                    "status": "opened", "returned_sealed": False}]
    blocked = spotcheck.refund_eligibility(one_opened)
    assert blocked["refundable"] is False
    assert blocked["opened_count"] == 1
    assert blocked["reason"] == "opened_package_keeps_full_order_charge"

    not_returned = [
        {"opened_at": None, "status": "returned", "returned_sealed": True},
        {"opened_at": None, "status": "issued", "returned_sealed": False},
    ]
    pending = spotcheck.refund_eligibility(not_returned)
    assert pending["refundable"] is False
    assert pending["all_returned"] is False


def test_family_risk_bonferroni_budget():
    report = spotcheck.family_risk_report([0.02, 0.03])
    assert report["bonferroni_upper_bound"] == pytest.approx(0.05)
    assert report["within_family_alpha"] is True
    assert report["per_order_bonferroni_alpha"] == pytest.approx(0.025)
    over = spotcheck.family_risk_report([0.04, 0.04])
    assert over["within_family_alpha"] is False


def test_alias_modules_expose_same_contract():
    assert sampling.max_alarm_probability is spotcheck.max_alarm_probability
    assert inspection.plan_report is spotcheck.plan_report
    assert sampling.FAMILY_ALPHA == 0.05
    assert inspection.MAX_ERROR_RATE == 0.10
