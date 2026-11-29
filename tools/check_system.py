"""Check system.yaml: against system.schema.json, and against the repository it describes.

    uv run tools/check_system.py

Besides the schema, it checks that system.yaml matches the code and the deployment:
every folder and file it names exists; each service lists exactly the environment
variables its app/config.py reads, with the same defaults; each call names an endpoint of
the called service's openapi.yaml; the services are the ones in docker-compose.yml; and the
Azure names follow the prefix and are the ones the CD workflow deploys to.
Exits 1 and lists every problem if anything does not match.
"""
import argparse
import ast
import json
import pathlib
import re
import sys

import yaml
from jsonschema import Draft202012Validator

ROOT = pathlib.Path(__file__).resolve().parent.parent


def read_yaml(path):
    with open(path, encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def config_env(config_py):
    """{NAME: default} for each env.get("NAME", default) and _number(env, "NAME", default)."""
    found = {}
    for node in ast.walk(ast.parse(config_py.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr == "get" and \
                isinstance(func.value, ast.Name) and func.value.id == "env":
            args = node.args
        elif isinstance(func, ast.Name) and func.id == "_number":
            args = node.args[1:]
        else:
            continue
        if isinstance(args[0], ast.Constant) and isinstance(args[0].value, str):
            default = args[1].value if len(args) > 1 and isinstance(args[1], ast.Constant) else None
            found[args[0].value] = default
    return found


def check(root):
    problems = []
    system = read_yaml(root / "system.yaml")
    schema = json.loads((root / "system.schema.json").read_text(encoding="utf-8"))
    for error in Draft202012Validator(schema).iter_errors(system):
        where = "/".join(str(p) for p in error.absolute_path) or "(top)"
        problems.append(f"schema: {where}: {error.message}")
    if problems:
        return problems  # the checks below assume the shape is right

    prefix = system["prefix"]
    services = system["services"]
    if system["student"].replace(".", "-") != prefix:
        problems.append("prefix must be the student name with dots replaced by hyphens")

    compose = read_yaml(root / "docker-compose.yml")["services"]
    for name, service in services.items():
        where = f"services.{name}"
        if name not in compose:
            problems.append(f"{where}: no service called {name} in docker-compose.yml")
        for key in ("path", "openapi", "migrations"):
            if not (root / service[key]).exists():
                problems.append(f"{where}.{key}: {service[key]} does not exist")
        migrations = sorted((root / service["migrations"]).glob("[0-9][0-9][0-9]_*.sql"))
        if not migrations:
            problems.append(f"{where}.migrations: no NNN_name.sql files")

        code = config_env(root / service["path"] / "app" / "config.py")
        declared = service["env"]
        for var in sorted(set(code) - set(declared)):
            problems.append(f"{where}.env: the code reads {var}, which is not listed")
        for var in sorted(set(declared) - set(code)):
            problems.append(f"{where}.env: {var} is listed but the code does not read it")
        for var in sorted(set(code) & set(declared)):
            spec, default = declared[var], code[var]
            if spec.get("secret"):
                if default not in (None, ""):
                    problems.append(f"{where}.env.{var}: marked secret but the code has a default")
            elif str(spec.get("default")) != str(default):
                problems.append(f"{where}.env.{var}: default {spec.get('default')!r}, "
                                f"code uses {default!r}")
        if str(service["port_default"]) != str(code.get("PORT")):
            problems.append(f"{where}.port_default: the code's PORT default is {code.get('PORT')}")

        for call in service.get("calls", []):
            target = call["service"]
            if target not in services:
                problems.append(f"{where}.calls: unknown service {target}")
                continue
            if call["url_env"] not in declared:
                problems.append(f"{where}.calls: {call['url_env']} is not in env")
            timeout_var = call["url_env"].replace("_URL", "_TIMEOUT_S")
            if timeout_var in declared and \
                    float(declared[timeout_var]["default"]) != float(call["timeout_s"]):
                problems.append(f"{where}.calls: timeout_s differs from {timeout_var}")
            paths = read_yaml(root / services[target]["openapi"])["paths"]
            for endpoint in call["endpoints"]:
                method, path = endpoint.split(" ", 1)
                if method.lower() not in paths.get(path, {}):
                    problems.append(f"{where}.calls: {endpoint} is not in "
                                    f"{services[target]['openapi']}")

        if service["azure"]["container_app"] != f"{prefix}-{name}":
            problems.append(f"{where}.azure.container_app should be {prefix}-{name}")
        if service["azure"]["sql_database"] != f"{prefix}-{name}-db":
            problems.append(f"{where}.azure.sql_database should be {prefix}-{name}-db")

    ui = system["ui"]
    if not (root / ui["path"]).is_dir():
        problems.append(f"ui.path: {ui['path']} does not exist")
    for target in ui["calls"]:
        if target not in services:
            problems.append(f"ui.calls: unknown service {target}")
    storage = prefix.replace("-", "") + "ui"
    if not re.fullmatch(storage + r"\d?", ui["storage_account"]):
        problems.append(f"ui.storage_account should be {storage}")
    if not system["public_url"].startswith(f"https://{ui['storage_account']}."):
        problems.append("public_url is not the storage account's static website")

    azure = system["azure"]
    expected = {"resource_group": f"rg-{prefix}", "container_apps_environment": f"{prefix}-env",
                "sql_server": f"{prefix}-sql"}
    for key, value in expected.items():
        if azure[key] != value:
            problems.append(f"azure.{key} should be {value}")

    cd_env = read_yaml(root / ".github" / "workflows" / "cd.yml").get("env", {})
    deployed = {"PREFIX": prefix, "RESOURCE_GROUP": azure["resource_group"],
                "ENVIRONMENT": azure["container_apps_environment"],
                "STORAGE_ACCOUNT": ui["storage_account"],
                "UI_ORIGIN": system["public_url"].rstrip("/")}
    for key, value in deployed.items():
        if key in cd_env and cd_env[key] != value:
            problems.append(f"cd.yml env {key} is {cd_env[key]!r}, system.yaml says {value!r}")
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=pathlib.Path, default=ROOT)
    args = parser.parse_args(argv)
    problems = check(args.root)
    for problem in problems:
        print(f"system.yaml: {problem}")
    if problems:
        sys.exit(1)
    print("system.yaml matches the schema, the code, docker-compose.yml and cd.yml")


if __name__ == "__main__":
    main()
