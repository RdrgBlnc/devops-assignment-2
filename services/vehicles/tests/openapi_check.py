"""Helpers for test_openapi.py: load this service's openapi.yaml and check answers against it.

The document is OpenAPI 3.1, whose schemas are JSON Schema 2020-12, so a response body is
checked with jsonschema, following the document's own $ref links.
"""
import re

import yaml
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from conftest import SERVICE_DIR

SPEC_URI = "urn:openapi"


def load_spec(path=None):
    with open(path or SERVICE_DIR / "openapi.yaml", encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def _pointer(*parts):
    return "/".join(str(p).replace("~", "~0").replace("/", "~1") for p in parts)


def response_schema(spec, path, method, status):
    """A schema that checks the body of `method path` answering `status`."""
    response = spec["paths"][path][method]["responses"][str(status)]
    where = ("paths", path, method, "responses", str(status))
    if "$ref" in response:  # a shared response in components/responses
        name = response["$ref"].rsplit("/", 1)[1]
        response = spec["components"]["responses"][name]
        where = ("components", "responses", name)
    assert "application/json" in response["content"], f"{method} {path} {status}: no JSON body"
    return {"$ref": f"{SPEC_URI}#/{_pointer(*where, 'content', 'application/json', 'schema')}"}


def component(name):
    return {"$ref": f"{SPEC_URI}#/components/schemas/{name}"}


def check(spec, schema, body):
    """Raise jsonschema.ValidationError if body does not match schema."""
    registry = Registry().with_resource(SPEC_URI, Resource(spec, specification=DRAFT202012))
    Draft202012Validator(schema, registry=registry).validate(body)


def flask_operations(app):
    """{("/vehicles/{reg_num}", "get"), ...} for every route of the app."""
    operations = set()
    for rule in app.url_map.iter_rules():
        if rule.endpoint == "static":
            continue
        path = re.sub(r"<(?:[a-z]+:)?([a-z_]+)>", r"{\1}", rule.rule)
        for method in rule.methods - {"HEAD", "OPTIONS"}:
            operations.add((path, method.lower()))
    return operations


def spec_operations(spec):
    methods = {"get", "post", "put", "patch", "delete"}
    return {(path, method) for path, item in spec["paths"].items() for method in item
            if method in methods}
