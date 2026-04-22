"""
Domain entities for the load optimizer.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Iterable, Sequence


@dataclass(frozen=True)
class Order:
    id: str
    payout_cents: int
    weight_lbs: int
    volume_cuft: int
    origin: str
    destination: str
    pickup_date: date
    delivery_date: date
    is_hazmat: bool

    def __post_init__(self) -> None:
        # Defensive invariants. The API layer should already have validated
        # these, but we double-check here so the optimizer is safe to call
        # directly from tests and batch jobs.
        if self.payout_cents < 0:
            raise ValueError(f"order {self.id}: payout_cents must be >= 0")
        if self.weight_lbs < 0:
            raise ValueError(f"order {self.id}: weight_lbs must be >= 0")
        if self.volume_cuft < 0:
            raise ValueError(f"order {self.id}: volume_cuft must be >= 0")
        if self.pickup_date > self.delivery_date:
            raise ValueError(
                f"order {self.id}: pickup_date must be <= delivery_date"
            )


@dataclass(frozen=True)
class Truck:
    id: str
    max_weight_lbs: int
    max_volume_cuft: int

    def __post_init__(self) -> None:
        if self.max_weight_lbs <= 0:
            raise ValueError("truck.max_weight_lbs must be > 0")
        if self.max_volume_cuft <= 0:
            raise ValueError("truck.max_volume_cuft must be > 0")


@dataclass(frozen=True)
class LoadPlan:
    """A (possibly empty) selection of orders to place on a truck."""

    truck: Truck
    orders: tuple[Order, ...] = field(default_factory=tuple)

    @property
    def total_payout_cents(self) -> int:
        return sum(o.payout_cents for o in self.orders)

    @property
    def total_weight_lbs(self) -> int:
        return sum(o.weight_lbs for o in self.orders)

    @property
    def total_volume_cuft(self) -> int:
        return sum(o.volume_cuft for o in self.orders)

    @property
    def utilization_weight_percent(self) -> float:
        if self.truck.max_weight_lbs == 0:
            return 0.0
        return round(100 * self.total_weight_lbs / self.truck.max_weight_lbs, 2)

    @property
    def utilization_volume_percent(self) -> float:
        if self.truck.max_volume_cuft == 0:
            return 0.0
        return round(100 * self.total_volume_cuft / self.truck.max_volume_cuft, 2)

    @property
    def selected_order_ids(self) -> list[str]:
        return [o.id for o in self.orders]


def empty_plan(truck: Truck) -> LoadPlan:
    return LoadPlan(truck=truck, orders=())


def order_ids(orders: Iterable[Order]) -> list[str]:
    return [o.id for o in orders]


__all__ = [
    "Order",
    "Truck",
    "LoadPlan",
    "empty_plan",
    "order_ids",
]
