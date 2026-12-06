"""Alias module for the without-replacement spot-check statistics.

The implementation lives in :mod:`src.domain.spotcheck`; this module re-exports
the same contract under the shorter sampling name.
"""

from src.domain.spotcheck import (
    ALARM_RULE,
    FAMILY_ALPHA,
    MAX_ERROR_RATE,
    arrange_packages,
    bonferroni_per_order_alpha,
    evaluate_draw_sequence,
    evaluate_plan,
    family_risk_report,
    hypergeometric_tail,
    max_alarm_probability,
    plan_report,
    refund_eligibility,
    worst_case_alarm_probability,
    worst_case_defects,
    alarm_probability_without_replacement,
)

__all__ = [
    "ALARM_RULE",
    "FAMILY_ALPHA",
    "MAX_ERROR_RATE",
    "arrange_packages",
    "bonferroni_per_order_alpha",
    "evaluate_draw_sequence",
    "evaluate_plan",
    "family_risk_report",
    "hypergeometric_tail",
    "max_alarm_probability",
    "plan_report",
    "refund_eligibility",
    "worst_case_alarm_probability",
    "worst_case_defects",
    "alarm_probability_without_replacement",
]
