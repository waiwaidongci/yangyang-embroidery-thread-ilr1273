"""Alias module for the blind spot-check inspection contract.

The implementation lives in :mod:`src.domain.spotcheck`; this module gives the
inspection-oriented vocabulary used by the handover story.
"""

from src.domain.spotcheck import (
    ALARM_RULE,
    FAMILY_ALPHA,
    MAX_ERROR_RATE,
    arrange_packages,
    bonferroni_per_order_alpha,
    calculate_max_alarm_probability,
    check_plan,
    evaluate_draw_sequence,
    evaluate_plan,
    family_risk_report,
    hypergeometric_alarm_probability,
    hypergeometric_tail,
    max_alarm_probability,
    plan_report,
    plan_risk,
    probability_of_at_least_one_alarm,
    refund_eligibility,
    worst_case_alarm_probability,
    worst_case_defects,
    alarm_probability,
    alarm_probability_without_replacement,
)

__all__ = [
    "ALARM_RULE", "FAMILY_ALPHA", "MAX_ERROR_RATE", "arrange_packages",
    "bonferroni_per_order_alpha", "calculate_max_alarm_probability", "check_plan",
    "evaluate_draw_sequence", "evaluate_plan", "family_risk_report",
    "hypergeometric_alarm_probability", "hypergeometric_tail",
    "max_alarm_probability", "plan_report", "plan_risk",
    "probability_of_at_least_one_alarm", "refund_eligibility",
    "worst_case_alarm_probability", "worst_case_defects", "alarm_probability",
    "alarm_probability_without_replacement",
]
