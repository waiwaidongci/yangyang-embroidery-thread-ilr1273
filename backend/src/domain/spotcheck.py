"""Blind three-axis colour-judgement spot-check plans.

The master seals the blind verdicts (判色包) of the re-embroidery photos and
samples the *approved* three-axis colour-difference determinations of one
motif.  The photos are arranged in a random order and sampled without
replacement.  Every order (每单) agrees a plan::

    draw_count       -- 抽到第几张 (the agreed checkpoint position / sample size)
    error_threshold  -- 累计判错几张就报警 (cumulative wrong judgements that alarm)

The alarm event "at least one alarm during the draw" is the hypergeometric
tail ``P(X >= error_threshold)`` where ``X`` is the number of wrong packets in
the ``draw_count`` draws.  Under the worst-case quality statement "错判至多一
成" (the misjudgement share is at most 10%) the population holds at most
``floor(population * 0.10)`` wrong packets; the tail is monotone in that
count, so the maximum alarm probability is attained at the cap.

The whole class (全班) shares one family-wise significance level of 5%.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_FLOOR
from math import comb
from random import Random
from typing import Any, Sequence

#: 错判至多一成 — the contracted upper bound on the misjudgement share.
MAX_ERROR_RATE: float = 0.10
#: 全班合用 5% — the shared family-wise alarm risk level.
FAMILY_ALPHA: float = 0.05

ALARM_RULE = "cumulative_errors_without_replacement"


def worst_case_defects(population: int, max_error_rate: float = MAX_ERROR_RATE) -> int:
    """Largest integer number of wrong packets satisfying ``M/N <= rate``."""
    population = int(population)
    if population < 0:
        raise ValueError("population must be non-negative")
    rate = Decimal(str(max_error_rate))
    if rate < 0 or rate > 1:
        raise ValueError("max_error_rate must lie in [0, 1]")
    return int((Decimal(population) * rate).to_integral_value(rounding=ROUND_FLOOR))


def _validate_plan(population: int, draw_count: int, error_threshold: int) -> None:
    if not isinstance(population, int) or population <= 0:
        raise ValueError("population must be a positive integer")
    if not isinstance(draw_count, int) or draw_count <= 0:
        raise ValueError("draw_count must be a positive integer")
    if not isinstance(error_threshold, int) or error_threshold <= 0:
        raise ValueError("error_threshold must be a positive integer")
    if error_threshold > draw_count:
        raise ValueError("error_threshold cannot exceed draw_count")
    if draw_count > population:
        raise ValueError("draw_count cannot exceed population size (sampling without replacement)")


def hypergeometric_tail(
    population: int,
    defective: int,
    draw_count: int,
    error_threshold: int,
) -> float:
    """``P(X >= error_threshold)`` for ``X ~ Hypergeometric(N, M, n)``.

    Exact integer combination arithmetic keeps the small contracted examples
    exact; the final ratio is a correctly rounded float.
    """
    _validate_plan(population, draw_count, error_threshold)
    if defective < 0 or defective > population:
        raise ValueError("defective count must lie within the population")
    if error_threshold <= 0:
        return 1.0
    if error_threshold > defective:
        return 0.0
    good = population - defective
    low = max(error_threshold, draw_count - good)
    high = min(draw_count, defective)
    if low > high:
        return 0.0
    ways = sum(
        comb(defective, j) * comb(good, draw_count - j)
        for j in range(low, high + 1)
    )
    return ways / comb(population, draw_count)


# A descriptive alias for callers that think in terms of the sampled alarm.
alarm_probability_without_replacement = hypergeometric_tail
alarm_probability = hypergeometric_tail
hypergeometric_alarm_probability = hypergeometric_tail


def max_alarm_probability(
    population: int,
    draw_count: int,
    error_threshold: int,
    max_error_rate: float = MAX_ERROR_RATE,
) -> float:
    """Maximum probability of at least one alarm under the error-rate cap.

    The hypergeometric tail is non-decreasing in the population defect count
    (couple populations by flipping a good packet to wrong), so the worst
    case is ``M = floor(N * max_error_rate)``.
    """
    _validate_plan(population, draw_count, error_threshold)
    worst_defects = worst_case_defects(population, max_error_rate)
    return hypergeometric_tail(population, worst_defects, draw_count, error_threshold)


# Explicit alias matching the wording of the handover note.
worst_case_alarm_probability = max_alarm_probability
probability_of_at_least_one_alarm = max_alarm_probability
calculate_max_alarm_probability = max_alarm_probability


def plan_report(
    population: int,
    draw_count: int,
    error_threshold: int,
    max_error_rate: float = MAX_ERROR_RATE,
    family_alpha: float = FAMILY_ALPHA,
) -> dict[str, Any]:
    """Full risk evaluation for one agreed order plan."""
    _validate_plan(population, draw_count, error_threshold)
    if not 0.0 <= family_alpha <= 1.0:
        raise ValueError("family_alpha must lie in [0, 1]")
    worst_defects = worst_case_defects(population, max_error_rate)
    probability = hypergeometric_tail(
        population, worst_defects, draw_count, error_threshold
    )
    within_alpha = probability <= family_alpha + 1e-12
    return {
        "rule": ALARM_RULE,
        "population_size": population,
        "draw_count": draw_count,
        "error_threshold": error_threshold,
        "max_error_rate": max_error_rate,
        "family_alpha": family_alpha,
        "alpha": family_alpha,
        "worst_case_defects": worst_defects,
        "max_alarm_probability": probability,
        "at_least_one_alarm_probability": probability,
        "alarm_probability": probability,
        "alpha_margin": family_alpha - probability,
        "within_class_alpha": within_alpha,
        "within_alpha": within_alpha,
        "alpha_compliant": within_alpha,
        "eligible": within_alpha,
        "compliant": within_alpha,
        "class_alpha_sharing": "shared_by_all_orders",
    }


# Alias used by route/preview callers.
evaluate_plan = plan_report
check_plan = plan_report
plan_risk = plan_report


def bonferroni_per_order_alpha(family_alpha: float, order_count: int) -> float:
    """Split the single class-wide 5% budget across ``order_count`` orders."""
    if order_count <= 0:
        raise ValueError("order_count must be positive")
    return family_alpha / order_count


def family_risk_report(
    probabilities: Sequence[float],
    family_alpha: float = FAMILY_ALPHA,
) -> dict[str, Any]:
    """Class-wide union bound over every order's worst-case alarm risk.

    ``sum(p_i)`` is the Bonferroni upper bound on the probability that at
    least one order alarms falsely; it is the conservative reading of "全班
    合用 5%".
    """
    total = sum(float(p) for p in probabilities)
    return {
        "order_count": len(probabilities),
        "family_alpha": family_alpha,
        "bonferroni_upper_bound": min(1.0, total),
        "sum_of_max_probabilities": total,
        "within_family_alpha": total <= family_alpha + 1e-12,
        "per_order_bonferroni_alpha": bonferroni_per_order_alpha(
            family_alpha, max(1, len(probabilities))
        ),
    }


def arrange_packages(package_ids: Sequence[Any], seed: int | None = None) -> list[Any]:
    """Return a random without-replacement arrangement of the packages.

    A fixed ``seed`` makes an order's random排 reproducible for audits; with
    ``seed=None`` the system RNG is used.  The returned list is the canonical
    draw order (position 1 is the first photo drawn).
    """
    ordered = list(package_ids)
    rng = Random(seed) if seed is not None else Random()
    rng.shuffle(ordered)
    return ordered


def evaluate_draw_sequence(
    wrong_flags: Sequence[bool | None],
    error_threshold: int,
) -> dict[str, Any]:
    """Adjudicate recorded verdicts in the order's canonical draw sequence.

    Records may arrive late or out of arrival order: adjudication always
    follows the persisted random arrangement (原单), never the arrival order.
    ``wrong_flags`` is indexed by draw position; ``None`` means that position
    has no verdict yet and is skipped while locating the crossing.

    Returns cumulative counts per position and the first position at which
    the cumulative wrong count reaches the threshold -- that position's
    package is the one that raised the alarm.
    """
    if error_threshold <= 0:
        raise ValueError("error_threshold must be positive")
    cumulative: list[int] = []
    running = 0
    alarm_position: int | None = None
    alarm_index: int | None = None
    for index, flag in enumerate(wrong_flags):
        if flag:
            running += 1
        cumulative.append(running)
        if alarm_position is None and running >= error_threshold and flag is not None:
            # The crossing is attributed to the position carrying the k-th
            # recorded wrong verdict in canonical order.
            alarm_position = index + 1
            alarm_index = index
    return {
        "cumulative_errors": cumulative,
        "alarmed": alarm_position is not None,
        "alarm_position": alarm_position,
        "alarm_index": alarm_index,
        "reached_errors": running,
    }


def refund_eligibility(packages: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Apply the cancellation/refund rule to an order's claimed packages.

    撤单可退额；已领的判色包全数原封退回才退。哪怕只拆一包也占足原单全程：
    any opened package makes the full order charge non-refundable.
    """
    count = len(packages)
    opened = [p for p in packages if p.get("opened_at") is not None or p.get("opened")]
    returned = [
        p for p in packages
        if p.get("returned_at") is not None or p.get("status") == "returned"
    ]
    sealed_returned = [
        p for p in packages
        if (p.get("returned_sealed") is True and p.get("opened_at") is None)
        or (p.get("status") == "returned" and p.get("returned_sealed") is True
            and p.get("opened_at") is None)
    ]
    all_returned = count > 0 and len(returned) == count
    all_sealed = count > 0 and len(sealed_returned) == count and not opened
    return {
        "package_count": count,
        "opened_count": len(opened),
        "returned_count": len(returned),
        "sealed_returned_count": len(sealed_returned),
        "all_returned": all_returned,
        "all_sealed_unopened": all_sealed,
        "refundable": all_returned and all_sealed,
        "reason": (
            "refundable" if all_returned and all_sealed
            else "opened_package_keeps_full_order_charge" if opened
            else "packages_not_all_returned_sealed"
        ),
    }
