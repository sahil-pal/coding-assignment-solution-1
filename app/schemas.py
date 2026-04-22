"""
Pydantic request / response schemas for the HTTP layer.

These are kept separate from the domain models on purpose:

* ``domain.py`` stays framework-free — it's easy to unit-test the optimizer
  without importing anything web-related.
* Pydantic does schema validation at the API boundary; once a request is
  accepted we build the immutable domain dataclasses from it.

Validation rules worth calling out:

* ``extra="forbid"`` — unknown fields are a 400, not silently ignored.
* ``payout_cents`` is an ``int`` (spec mandates integer cents, no floats).
  The upper bound ``< 2**63`` keeps values in signed 64-bit range so the
  contract is portable to Java/Go/C# clients.
* ``pickup_date <= delivery_date`` is enforced here as well as in the
  domain layer; we want a friendly 400 instead of a 500.
* Order ids must be unique within a request — duplicates would corrupt the
  output's ``selected_order_ids`` list.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Hard upper bound on request size. Spec guarantees n <= 22; we allow some
# headroom but refuse much larger inputs so the optimizer's worst-case
# runtime stays bounded.
MAX_ORDERS = 50

# Signed 64-bit ceiling — matches the "use 64-bit integers for money" rule
# in the spec. Python ints are unbounded so we enforce the bound explicitly.
INT64_MAX = 2**63 - 1


class OrderDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Annotated[str, Field(min_length=1, max_length=128)]
    payout_cents: Annotated[int, Field(ge=0, le=INT64_MAX)]
    weight_lbs: Annotated[int, Field(ge=0, le=10_000_000)]
    volume_cuft: Annotated[int, Field(ge=0, le=1_000_000)]
    origin: Annotated[str, Field(min_length=1, max_length=128)]
    destination: Annotated[str, Field(min_length=1, max_length=128)]
    pickup_date: date
    delivery_date: date
    is_hazmat: bool

    @model_validator(mode="after")
    def _check_window(self) -> "OrderDTO":
        if self.pickup_date > self.delivery_date:
            raise ValueError(
                f"order {self.id}: pickup_date must be <= delivery_date"
            )
        return self


class TruckDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Annotated[str, Field(min_length=1, max_length=128)]
    max_weight_lbs: Annotated[int, Field(gt=0, le=10_000_000)]
    max_volume_cuft: Annotated[int, Field(gt=0, le=1_000_000)]


ObjectiveName = Literal["revenue", "utilization", "blended"]


class OptimizeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    truck: TruckDTO
    orders: Annotated[list[OrderDTO], Field(max_length=MAX_ORDERS)]
    # Optional knobs — default behavior matches the spec's example.
    objective: Optional[ObjectiveName] = None
    alpha: Optional[Annotated[float, Field(ge=0.0, le=1.0)]] = None

    @model_validator(mode="after")
    def _check_unique_ids(self) -> "OptimizeRequest":
        seen: set[str] = set()
        for o in self.orders:
            if o.id in seen:
                raise ValueError(f"duplicate order id '{o.id}'")
            seen.add(o.id)
        return self

    @model_validator(mode="after")
    def _alpha_only_with_blended(self) -> "OptimizeRequest":
        if self.alpha is not None and self.objective != "blended":
            raise ValueError("alpha is only valid when objective='blended'")
        return self


class OptimizeResponse(BaseModel):
    truck_id: str
    selected_order_ids: list[str]
    total_payout_cents: int
    total_weight_lbs: int
    total_volume_cuft: int
    utilization_weight_percent: float
    utilization_volume_percent: float


__all__ = [
    "MAX_ORDERS",
    "OrderDTO",
    "TruckDTO",
    "OptimizeRequest",
    "OptimizeResponse",
]
