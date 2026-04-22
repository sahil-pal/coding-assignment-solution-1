"""
FastAPI application — thin HTTP shell around ``LoadOptimizer``.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .domain import Order, Truck
from .objectives import resolve as resolve_objective
from .optimizer import LoadOptimizer
from .schemas import OptimizeRequest, OptimizeResponse

logger = logging.getLogger("smartload")

# 256 KiB is comfortably larger than any valid 22-order payload but small
# enough to shed abusive requests cheaply. Tune if the spec's n grows.
MAX_BODY_BYTES = 256 * 1024


def create_app() -> FastAPI:
    """Application factory — makes testing simpler."""
    app = FastAPI(
        title="SmartLoad Optimization API",
        version="1.0.0",
        description=(
            "Stateless service that picks the revenue-optimal set of orders "
            "a truck can carry given weight, volume, route and time-window "
            "constraints."
        ),
    )

    # ---- middleware: body-size guard (emits 413) -------------------------
    @app.middleware("http")
    async def _limit_body_size(request: Request, call_next):  # type: ignore[no-untyped-def]
        # Content-Length is advisory but sufficient for well-behaved clients.
        # Malicious clients that lie about length will still be bounded by
        # Uvicorn's own limits and Pydantic's max_length constraints.
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > MAX_BODY_BYTES:
                    return JSONResponse(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        content={
                            "detail": (
                                f"payload exceeds {MAX_BODY_BYTES} bytes"
                            )
                        },
                    )
            except ValueError:
                # Malformed Content-Length — let the stack reject it.
                pass
        return await call_next(request)

    # ---- error handlers --------------------------------------------------
    @app.exception_handler(RequestValidationError)
    async def _handle_validation(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": exc.errors()},
        )

    @app.exception_handler(ValidationError)
    async def _handle_pydantic_error(
        request: Request, exc: ValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": exc.errors()},
        )

    @app.exception_handler(ValueError)
    async def _handle_value_error(
        request: Request, exc: ValueError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": str(exc)},
        )

    # ---- routes ----------------------------------------------------------
    @app.get("/healthz", tags=["ops"])
    def healthz() -> dict[str, str]:
        """Lightweight liveness probe. No dependencies to check."""
        return {"status": "ok"}

    # Alias kept for compatibility with Java-shop expectations.
    @app.get("/actuator/health", tags=["ops"], include_in_schema=False)
    def actuator_health() -> dict[str, str]:
        return {"status": "UP"}

    @app.post(
        "/api/v1/load-optimizer/optimize",
        response_model=OptimizeResponse,
        tags=["optimizer"],
        status_code=status.HTTP_200_OK,
    )
    def optimize(req: OptimizeRequest) -> OptimizeResponse:
        truck = Truck(
            id=req.truck.id,
            max_weight_lbs=req.truck.max_weight_lbs,
            max_volume_cuft=req.truck.max_volume_cuft,
        )
        orders = [
            Order(
                id=o.id,
                payout_cents=o.payout_cents,
                weight_lbs=o.weight_lbs,
                volume_cuft=o.volume_cuft,
                origin=o.origin,
                destination=o.destination,
                pickup_date=o.pickup_date,
                delivery_date=o.delivery_date,
                is_hazmat=o.is_hazmat,
            )
            for o in req.orders
        ]

        try:
            objective = resolve_objective(truck, req.objective, req.alpha)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        plan = LoadOptimizer(objective=objective).optimize(truck, orders)

        return OptimizeResponse(
            truck_id=truck.id,
            selected_order_ids=plan.selected_order_ids,
            total_payout_cents=plan.total_payout_cents,
            total_weight_lbs=plan.total_weight_lbs,
            total_volume_cuft=plan.total_volume_cuft,
            utilization_weight_percent=plan.utilization_weight_percent,
            utilization_volume_percent=plan.utilization_volume_percent,
        )

    return app


# Module-level ASGI app so ``uvicorn app.main:app`` works out of the box.
app = create_app()
