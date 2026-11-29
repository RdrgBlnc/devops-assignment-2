"""openapi.yaml must be a valid OpenAPI document and describe the code as it is: the same
endpoints, and answers whose bodies match the documented schemas. And what this service
expects from the vehicles service must match the vehicles service's own document.

Run with:
    uv run pytest tests/test_openapi.py -v
"""
from datetime import date, timedelta

import pytest
from openapi_spec_validator import validate

from conftest import SERVICE_DIR
from openapi_check import (
    check, component, flask_operations, load_spec, response_schema, spec_operations,
)

VEHICLES_SPEC = SERVICE_DIR.parent / "vehicles" / "openapi.yaml"


@pytest.fixture(scope="module")
def spec():
    return load_spec()


def test_document_is_valid_openapi(spec):
    validate(spec)


def test_documents_exactly_the_endpoints_of_the_code(spec, app):
    assert flask_operations(app) == spec_operations(spec)


def days(n):
    return (date.today() + timedelta(days=n)).isoformat()


def answers(client, store, vehicles):
    """(path, method, response) for one call of every endpoint and its errors."""
    store.add_customer(1)
    store.add_customer(2)
    store.add_rental(1, customer_id=1, status="pending")
    store.add_rental(2, customer_id=2, status="returned")
    vehicles.add("A1", daily_rate=20.5)
    vehicles.add("M1", status="maintenance")
    booking = {"customer_id": 1, "car_reg_num": "A1", "start_date": days(2), "end_date": days(5)}

    def book(**change):
        return client.post("/rentals", json={**booking, **change})

    def change(rental_id, body):
        return client.patch(f"/rentals/{rental_id}", json=body)

    def cancel(rental_id, customer_id):
        return client.post(f"/rentals/{rental_id}/cancel", json={"customer_id": customer_id})

    calls = [
        ("/health", "get", lambda: client.get("/health")),
        ("/meta", "get", lambda: client.get("/meta")),
        ("/stats", "get", lambda: client.get("/stats")),
        ("/customers", "get", lambda: client.get("/customers?search=jane&location=madrid")),
        ("/customers", "get", lambda: client.get("/customers?limit=0")),
        ("/customers/{customer_id}", "get", lambda: client.get("/customers/1")),
        ("/customers/{customer_id}", "get", lambda: client.get("/customers/99")),
        ("/rentals", "get", lambda: client.get("/rentals?status=pending&customer_id=1")),
        ("/rentals", "get", lambda: client.get("/rentals?status=lost")),
        ("/rentals", "post", lambda: book()),                                   # 201
        ("/rentals", "post", lambda: book(total_price=1)),                      # 400
        ("/rentals", "post", lambda: book(customer_id=42)),                     # 404
        ("/rentals", "post", lambda: book(car_reg_num="M1")),                   # 409
        ("/rentals/{rental_id}", "get", lambda: client.get("/rentals/1")),
        ("/rentals/{rental_id}", "get", lambda: client.get("/rentals/99")),
        ("/rentals/{rental_id}", "patch", lambda: change(1, {"status": "confirmed"})),  # 200
        ("/rentals/{rental_id}", "patch", lambda: change(1, {"x": 1})),                 # 400
        ("/rentals/{rental_id}", "patch", lambda: change(2, {"status": "active"})),     # 409
        ("/rentals/{rental_id}", "patch", lambda: change(99, {"status": "active"})),    # 404
        ("/rentals/{rental_id}/cancel", "post", lambda: cancel(1, 1)),          # 200
        ("/rentals/{rental_id}/cancel", "post", lambda: cancel(1, 2)),          # 403
        ("/rentals/{rental_id}/cancel", "post", lambda: cancel(2, 2)),          # 409
        ("/rentals/{rental_id}/cancel", "post", lambda: cancel(99, 2)),         # 404
        ("/rentals/{rental_id}/cancel", "post", lambda: client.post("/rentals/1/cancel", json={})),
    ]
    return [(path, method, call()) for path, method, call in calls]


def test_answers_match_the_documented_schemas(spec, client, store, vehicles):
    seen = set()
    for path, method, response in answers(client, store, vehicles):
        assert str(response.status_code) in spec["paths"][path][method]["responses"], \
            (method, path, response.status_code, response.get_json())
        check(spec, response_schema(spec, path, method, response.status_code), response.get_json())
        seen.add(response.status_code)
    assert {200, 201, 400, 403, 404, 409} <= seen


def test_failures_match_the_schemas(spec, client, store, vehicles):
    from app.db import DatabaseUnavailable

    store.add_customer(1)
    vehicles.down = "timed out after 2.0s"
    booking = {"customer_id": 1, "car_reg_num": "A1", "start_date": days(2), "end_date": days(5)}
    no_vehicles = client.post("/rentals", json=booking)
    assert no_vehicles.status_code == 503
    check(spec, response_schema(spec, "/rentals", "post", 503), no_vehicles.get_json())

    store.ping_result = False
    check(spec, response_schema(spec, "/health", "get", 503), client.get("/health").get_json())
    store.fail_with = DatabaseUnavailable("paused")
    down = client.get("/customers")
    assert down.status_code == 503
    check(spec, response_schema(spec, "/customers", "get", 503), down.get_json())


class TestContractWithVehicles:
    """The one call across the seam, checked against the vehicles service's document."""

    @pytest.fixture(scope="class")
    def vehicles_spec(self):
        if not VEHICLES_SPEC.exists():
            pytest.skip("the vehicles service's openapi.yaml is not in this checkout")
        return load_spec(VEHICLES_SPEC)

    def test_the_called_endpoint_exists_there(self, vehicles_spec):
        responses = vehicles_spec["paths"]["/vehicles/{reg_num}"]["get"]["responses"]
        assert {"200", "404"} <= set(responses)

    def test_the_fields_the_client_reads_are_required_there(self, vehicles_spec):
        required = vehicles_spec["components"]["schemas"]["Vehicle"]["required"]
        assert {"reg_num", "status", "daily_rate"} <= set(required)

    def test_the_stand_in_used_by_the_cross_service_test_answers_like_vehicles(
            self, vehicles_spec):
        from test_vehicles_integration import StubVehicles

        stub = StubVehicles()
        try:
            stub.vehicle("A1")
            status, body, _ = stub.answers["A1"]
            assert status == 200
            check(vehicles_spec, component("Vehicle"), body)
        finally:
            stub.stop()

    def test_the_rate_type_matches(self, vehicles_spec):
        rate = vehicles_spec["components"]["schemas"]["Vehicle"]["properties"]["daily_rate"]
        assert rate["type"] == "number"
