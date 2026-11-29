"""openapi.yaml must be a valid OpenAPI document and describe the code as it is:
the same endpoints, and answers whose bodies match the documented schemas.

Run with:
    uv run pytest tests/test_openapi.py -v
"""
import pytest
from openapi_spec_validator import validate

from openapi_check import (
    check, component, flask_operations, load_spec, response_schema, spec_operations,
)


@pytest.fixture(scope="module")
def spec():
    return load_spec()


def test_document_is_valid_openapi(spec):
    validate(spec)


def test_documents_exactly_the_endpoints_of_the_code(spec, app):
    assert flask_operations(app) == spec_operations(spec)


def test_every_operation_documents_its_success_answer(spec):
    for path, item in spec["paths"].items():
        for method, operation in item.items():
            if method == "parameters":
                continue
            assert {"200", "201", "202"} & set(operation["responses"]), (method, path)


def answers(client, store):
    """(path, method, status, response) for one call of every endpoint and its errors."""
    store.add(reg_num="A1")
    store.add(reg_num="M1", status="maintenance")
    new = {"reg_num": "NEW1", "type": "car", "brand": "Kia", "model": "Rio", "plate": "9 Z",
           "location": "valencia", "fuel": "hybrid", "transmission": "manual", "seat_num": 5,
           "manufacture_date": "2024-01-10", "km": 10, "daily_rate": 30.5, "category": "economy"}

    def patch(reg_num, body):
        return client.patch(f"/vehicles/{reg_num}", json=body)

    def transport(reg_num, destination):
        return client.post("/transport", json={"reg_num": reg_num, "destination": destination})

    calls = [
        ("/health", "get", lambda: client.get("/health")),
        ("/meta", "get", lambda: client.get("/meta")),
        ("/stats", "get", lambda: client.get("/stats")),
        ("/vehicles", "get", lambda: client.get("/vehicles?location=madrid&sort_by=price_asc")),
        ("/vehicles", "get", lambda: client.get("/vehicles?limit=0")),
        ("/vehicles", "post", lambda: client.post("/vehicles", json=new)),
        ("/vehicles", "post", lambda: client.post("/vehicles", json=new)),           # 409
        ("/vehicles", "post", lambda: client.post("/vehicles", json={"x": 1})),      # 400
        ("/vehicles/{reg_num}", "get", lambda: client.get("/vehicles/A1")),
        ("/vehicles/{reg_num}", "get", lambda: client.get("/vehicles/NOPE")),
        ("/vehicles/{reg_num}", "patch", lambda: patch("A1", {"daily_rate": 41})),
        ("/vehicles/{reg_num}", "patch", lambda: patch("A1", {"km": 1})),               # 400
        ("/vehicles/{reg_num}", "patch", lambda: patch("NOPE", {"status": "active"})),  # 404
        ("/transport", "post", lambda: transport("A1", "sevilla")),                     # 202
        ("/transport", "post", lambda: transport("A1", "malaga")),     # 409 already queued
        ("/transport", "post", lambda: transport("M1", "malaga")),     # 409 not active
        ("/transport", "post", lambda: transport("NOPE", "malaga")),   # 404
        ("/transport", "post", lambda: client.post("/transport", json={"reg_num": "A1"})),  # 400
        ("/transport/queue", "get", lambda: client.get("/transport/queue")),
    ]
    return [(path, method, call()) for path, method, call in calls]


def test_answers_match_the_documented_schemas(spec, client, store):
    seen = set()
    for path, method, response in answers(client, store):
        assert str(response.status_code) in spec["paths"][path][method]["responses"], \
            (method, path, response.status_code, response.get_json())
        check(spec, response_schema(spec, path, method, response.status_code), response.get_json())
        seen.add(response.status_code)
    assert {200, 201, 202, 400, 404, 409} <= seen


def test_database_and_health_failures_match_the_schemas(spec, client, store):
    from app.db import DatabaseUnavailable

    store.ping_result = False
    unhealthy = client.get("/health")
    check(spec, response_schema(spec, "/health", "get", 503), unhealthy.get_json())
    store.fail_with = DatabaseUnavailable("paused")
    down = client.get("/vehicles")
    assert down.status_code == 503
    check(spec, response_schema(spec, "/vehicles", "get", 503), down.get_json())


def test_vehicle_schema_rejects_a_wrong_body(spec):
    from jsonschema import ValidationError

    with pytest.raises(ValidationError):
        check(spec, component("Vehicle"), {"reg_num": "A1"})
