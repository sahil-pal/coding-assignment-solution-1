"""
Pluggable objective functions for the load optimizer.

An Objective scores a candidate selection by its running totals:
    (payout_cents, weight_lbs, volume_cuft) -> int

Scores are integers so comparisons are exact (the spec forbids float money),
and so the optimizer's inner loop avoids any floating-point work.

We expose three objectives:

* ``revenue`` — the default. Score = payout_cents.
* ``utilization`` — maximize how full the truck is. Blends weight and
  volume utilization into a single integer 0..10_000.
* ``blended(alpha)`` — weighted mix. ``alpha`` in [0, 1]:
    alpha = 1.0 → pure revenue
    alpha = 0.0 → pure utilization
    alpha = 0.5 → equal weight

Objective factories take the ``Truck`` so they can close over the
capacities without the optimizer having to pass them around per call.
Keeping the inner signature small keeps the hot recursion fast.
"""

from __future__ import annotations

from typing import Callable

from .domain import Truck

# (payout_cents, weight_lbs, volume_cuft) -> integer score
Objective = Callable[[int, int, int], int]

# Scale for utilization. 10_000 gives us 0.01% resolution while staying well
# within 64-bit int range for any realistic truck.
_UTIL_SCALE = 10_000


def revenue_objective() -> Objective:
    """Score = payout in cents. Monotonically increasing in payout."""

    def _revenue(payout_cents: int, weight_lbs: int, volume_cuft: int) -> int:
        return payout_cents

    _revenue.__name__ = "revenue"
    return _revenue


def utilization_objective(truck: Truck, scale: int = _UTIL_SCALE) -> Objective:
    """
    Score = average of weight and volume utilization, scaled to integer.

    A truck 80% weight-full and 60% volume-full scores ``0.7 * scale = 7000``.
    """
    max_w = max(truck.max_weight_lbs, 1)
    max_v = max(truck.max_volume_cuft, 1)

    def _utilization(payout_cents: int, weight_lbs: int, volume_cuft: int) -> int:
        w = weight_lbs * scale // max_w
        v = volume_cuft * scale // max_v
        return (w + v) // 2

    _utilization.__name__ = "utilization"
    return _utilization


def blended_objective(truck: Truck, alpha: float) -> Objective:
    """
    Weighted sum of revenue and utilization.

    We convert alpha to permille (0..1000) so the final score stays in
    integer arithmetic. The exact constant used to rescale utilization
    into "cent-equivalent" units is arbitrary — this objective is for
    experimentation ("prefer fuller trucks even at a revenue cost"), not
    for financial reporting.
    """
    if not 0.0 <= alpha <= 1.0:
        raise ValueError("alpha must be in [0, 1]")

    alpha_permille = int(round(alpha * 1000))
    beta_permille = 1000 - alpha_permille
    util = utilization_objective(truck)

    def _blended(payout_cents: int, weight_lbs: int, volume_cuft: int) -> int:
        rev_term = alpha_permille * payout_cents
        util_term = beta_permille * util(payout_cents, weight_lbs, volume_cuft) * 100
        return rev_term + util_term

    _blended.__name__ = f"blended_alpha_{alpha:.2f}"
    return _blended


def resolve(truck: Truck, name: str | None, alpha: float | None = None) -> Objective:
    """
    Look up an objective by name. Defaults to ``revenue``.

    Raises ``ValueError`` for unknown names so the API layer can surface
    a 400 with a helpful message instead of a 500.
    """
    if name is None or name == "revenue":
        return revenue_objective()
    if name == "utilization":
        return utilization_objective(truck)
    if name == "blended":
        return blended_objective(truck, alpha if alpha is not None else 0.5)
    raise ValueError(
        "unknown objective "
        f"'{name}'; expected one of: revenue, utilization, blended"
    )


__all__ = [
    "Objective",
    "revenue_objective",
    "utilization_objective",
    "blended_objective",
    "resolve",
]
