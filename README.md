# SmartLoad Optimization API

Stateless HTTP service that, given a truck's capacity and a list of available
orders, returns the revenue-optimal subset the truck can legally carry on a
single lane — respecting weight, volume, hazmat, route, and time-window
constraints.

Built with **Python 3.12 + FastAPI** and packaged Docker
image. The service holds no state between requests, uses no database, and
listens on port `8080`.

---

## How to run

```bash
git clone <your-repo>
cd <folder>
docker compose up --build
# → Service will be available at http://localhost:8080
```

### Health check

```bash
curl http://localhost:8080/healthz
# {"status":"ok"}
```

(An `/actuator/health` alias is also exposed for Java-shop-familiar tooling.)

### Example request

```bash
curl -X POST http://localhost:8080/api/v1/load-optimizer/optimize \
  -H "Content-Type: application/json" \
  -d @sample-request.json
```

Returns:

```json
{
  "truck_id": "truck-123",
  "selected_order_ids": ["ord-001", "ord-002"],
  "total_payout_cents": 430000,
  "total_weight_lbs": 30000,
  "total_volume_cuft": 2100,
  "utilization_weight_percent": 68.18,
  "utilization_volume_percent": 70.0
}
```

### Project layout

```
app/
  __init__.py
  domain.py       # framework-free dataclasses (Order, Truck, LoadPlan)
  objectives.py   # pluggable scoring functions
  optimizer.py    # branch-and-bound core
  schemas.py      # Pydantic request/response DTOs
  main.py         # FastAPI app: routes, middleware, error handlers
tests/
  conftest.py
  test_optimizer.py  # algorithm tests + brute-force fuzz + performance
  test_api.py        # HTTP-layer tests (happy path, 400, 413, …)
Dockerfile          # multi-stage, non-root, healthcheck
docker-compose.yml  # single service; no DB by design
sample-request.json
```
