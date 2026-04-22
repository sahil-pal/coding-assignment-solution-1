"""
Load optimizer core.

Problem recap
-------------
Given a ``Truck`` (weight + volume capacity) and a list of ``Order``s, pick
the subset that maximizes an objective (default: revenue in cents) subject to:

* ``sum(weight) <= truck.max_weight_lbs``
* ``sum(volume) <= truck.max_volume_cuft``
* All selected orders share the same ``(origin, destination)`` lane
* All selected orders share the same ``is_hazmat`` flag (hazmat cannot mix
  with non-hazmat — the chosen interpretation of the spec)
* The intersection of pickup/delivery windows is non-empty, i.e.
  ``max(pickup_date) <= min(delivery_date)`` across the selection

Approach
--------
The upper bound on input size is ``n <= 22`` (4M subsets). We first split the
orders into *compatibility classes* keyed by ``(origin, destination, is_hazmat)``.
Orders in different classes can never appear together, so the problem
decomposes into independent per-class 2D-knapsack-with-time-window problems.

Within each class we run a depth-first branch-and-bound. The branching order
is "highest payout first", which finds a strong incumbent solution early and
makes the suffix-payout upper bound (for the revenue objective) tight. Three
prunes fire at each node:

1. Capacity: dropping the current candidate if its weight or volume already
   exceeds the truck's limits.
2. Time window: dropping candidates whose running
   ``max(pickup) > min(delivery)``.
3. Revenue bound: when the objective is pure revenue, skip any subtree whose
   best-possible payout can't beat the current incumbent.

For non-revenue objectives (utilization, blended) the revenue bound isn't
valid, so only prunes 1 and 2 apply. Capacity + time pruning alone keeps the
tree small for realistic inputs at ``n <= 22``.

The algorithm is deterministic, stateless, and allocation-light in the hot
loop: we mutate a ``chosen`` list via ``append``/``pop`` rather than building
new tuples at every node.

Caching
-------
The service itself is stateless by design (spec requirement). A useful caching
strategy for production would live at the *request* boundary: memoize by a
hash of ``(truck capacities, sorted order fingerprints, objective)``. That
turns identical rebids into O(1). Not implemented here to keep the service
stateless and honest to the spec, but the pure ``LoadOptimizer`` is safe to
wrap in an LRU cache if needed.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Sequence

from .domain import LoadPlan, Order, Truck
from .objectives import Objective, revenue_objective


class LoadOptimizer:
    """Stateless optimizer. Safe to share across threads."""

    def __init__(self, objective: Objective | None = None) -> None:
        self._objective: Objective = objective or revenue_objective()
        # The revenue-based suffix-payout upper bound is only valid when the
        # score function is monotonically non-decreasing in payout *and*
        # independent of weight/volume — i.e., the pure-revenue objective.
        self._use_revenue_bound = self._objective.__name__ == "revenue"

    # ---- public API -------------------------------------------------------

    def optimize(self, truck: Truck, orders: Sequence[Order]) -> LoadPlan:
        """Return the best ``LoadPlan`` for the truck under the objective."""
        # Drop orders that can't possibly fit by themselves. This also guards
        # against divide-by-zero and other edge cases downstream.
        viable = [
            o for o in orders
            if o.weight_lbs <= truck.max_weight_lbs
            and o.volume_cuft <= truck.max_volume_cuft
        ]

        # Split into compatibility classes. Two orders can only ride together
        # if their (origin, destination, hazmat) triple matches.
        groups: dict[tuple[str, str, bool], list[Order]] = defaultdict(list)
        for o in viable:
            groups[(o.origin, o.destination, o.is_hazmat)].append(o)

        # Empty selection is always feasible — it's our initial incumbent.
        best_plan = LoadPlan(truck=truck, orders=())
        best_score = self._objective(0, 0, 0)

        for group in groups.values():
            candidate = self._solve_group(truck, group)
            cand_score = self._objective(
                candidate.total_payout_cents,
                candidate.total_weight_lbs,
                candidate.total_volume_cuft,
            )
            if cand_score > best_score:
                best_plan, best_score = candidate, cand_score

        return best_plan

    # ---- per-compatibility-class solver ----------------------------------

    def _solve_group(self, truck: Truck, orders: list[Order]) -> LoadPlan:
        if not orders:
            return LoadPlan(truck=truck, orders=())

        # Sort descending by payout so strong incumbents show up fast.
        ordered = sorted(orders, key=lambda o: -o.payout_cents)
        n = len(ordered)

        # suffix_payout[i] = sum of payouts for ordered[i:]
        suffix_payout = [0] * (n + 1)
        for i in range(n - 1, -1, -1):
            suffix_payout[i] = suffix_payout[i + 1] + ordered[i].payout_cents

        # Cache locals for hot-loop speed.
        objective = self._objective
        use_revenue_bound = self._use_revenue_bound
        max_w = truck.max_weight_lbs
        max_v = truck.max_volume_cuft

        best_score = objective(0, 0, 0)
        best_selection: list[Order] = []
        chosen: list[Order] = []

        def recurse(
            i: int,
            cw: int,           # current weight
            cv: int,           # current volume
            cp: int,           # current payout
            mp: date | None,   # running max(pickup_date)
            md: date | None,   # running min(delivery_date)
        ) -> None:
            nonlocal best_score, best_selection

            score = objective(cp, cw, cv)
            if score > best_score:
                best_score = score
                best_selection = chosen.copy()

            if i == n:
                return

            # Revenue upper-bound prune: even grabbing all remaining payouts
            # can't beat the incumbent, so this subtree is hopeless. Only
            # valid when score == payout (pure revenue objective).
            if use_revenue_bound and cp + suffix_payout[i] <= best_score:
                return

            o = ordered[i]

            # --- branch 1: include o ---------------------------------------
            nw = cw + o.weight_lbs
            nv = cv + o.volume_cuft
            if nw <= max_w and nv <= max_v:
                nmp = o.pickup_date if mp is None else (
                    mp if mp >= o.pickup_date else o.pickup_date
                )
                nmd = o.delivery_date if md is None else (
                    md if md <= o.delivery_date else o.delivery_date
                )
                if nmp <= nmd:
                    chosen.append(o)
                    recurse(i + 1, nw, nv, cp + o.payout_cents, nmp, nmd)
                    chosen.pop()

            # --- branch 2: exclude o ---------------------------------------
            recurse(i + 1, cw, cv, cp, mp, md)

        recurse(0, 0, 0, 0, None, None)
        return LoadPlan(truck=truck, orders=tuple(best_selection))


__all__ = ["LoadOptimizer"]
