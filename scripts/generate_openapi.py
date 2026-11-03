"""Export customer-approved OpenAPI subsets from the service source tree."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from typing import Any

EXPORTS = {
    "customer-controller": {
        "project": "customer-controller",
        "module": "customer_controller.main",
        "prefixes": (
            "/api/v1/builds",
            "/api/v1/images",
            "/api/v1/workloads",
        ),
        "exact": (
            "/api/v1/storage/pvcs",
            "/api/v1/storage/volumes",
            "/api/v1/storage/volumes/{name}",
            "/api/v1/storage/summary",
        ),
        "methods": {
            "/api/v1/storage/pvcs": ("get",),
            "/api/v1/storage/volumes": ("get", "post"),
            "/api/v1/storage/volumes/{name}": ("get", "delete"),
            "/api/v1/storage/summary": ("get",),
        },
        "gateway": "/customer-controller",
    },
    "storage": {
        "project": "downlink-service",
        "module": "downlink_service.main",
        "prefixes": (),
        "exact": (
            "/api/v1/files/{pvc_name}",
            "/api/v1/files/{pvc_name}/{relative_path}",
        ),
        "methods": {
            "/api/v1/files/{pvc_name}": ("get",),
            "/api/v1/files/{pvc_name}/{relative_path}": ("get", "put"),
        },
        "gateway": "/downlink",
    },
    "telemetry": {
        "project": "telemetry-service",
        "module": "telemetry_service.main",
        "prefixes": ("/api/v1/telemetry/",),
        "gateway": "/telemetry",
    },
}

HTTP_METHODS = {"delete", "get", "head", "options", "patch", "post", "put", "trace"}


def load_schema(project: Path, module: str) -> dict[str, Any]:
    command = (
        f"import json; from {module} import app; "
        "print(json.dumps(app.openapi(), separators=(',', ':')))"
    )
    result = subprocess.run(
        ["uv", "run", "python", "-c", command],
        cwd=project,
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


def referenced_schemas(value: object) -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        reference = value.get("$ref")
        if isinstance(reference, str) and reference.startswith("#/components/schemas/"):
            found.add(reference.rsplit("/", 1)[-1])
        for child in value.values():
            found.update(referenced_schemas(child))
    elif isinstance(value, list):
        for child in value:
            found.update(referenced_schemas(child))
    return found


def sanitize(value: object) -> object:
    if isinstance(value, dict):
        return {
            key: sanitize(child)
            for key, child in value.items()
            if key not in {"description", "externalDocs"}
        }
    if isinstance(value, list):
        return [sanitize(child) for child in value]
    return value


def customer_subset(schema: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    exact = set(config.get("exact", ()))
    paths = {}
    for path, operations in schema["paths"].items():
        if path not in exact and not any(
            path.startswith(prefix) for prefix in config["prefixes"]
        ):
            continue
        allowed_methods = set(config.get("methods", {}).get(path, HTTP_METHODS))
        filtered = {
            key: value
            for key, value in operations.items()
            if key not in HTTP_METHODS or key in allowed_methods
        }
        for method in HTTP_METHODS & filtered.keys():
            filtered[method]["security"] = [{"bearerAuth": []}]
        paths[path] = sanitize(filtered)

    all_schemas = schema.get("components", {}).get("schemas", {})
    required = referenced_schemas(paths)
    pending = list(required)
    while pending:
        name = pending.pop()
        for dependency in referenced_schemas(all_schemas.get(name, {})) - required:
            required.add(dependency)
            pending.append(dependency)

    return {
        "openapi": schema["openapi"],
        "info": {
            **schema["info"],
            "title": f"OmniCloud {schema['info']['title']} customer API",
            "description": "Generated customer-facing subset for the controlled pilot.",
        },
        "servers": [{"url": f"https://api.dphi.space{config['gateway']}"}],
        "paths": paths,
        "components": {
            "schemas": {name: sanitize(all_schemas[name]) for name in sorted(required)},
            "securitySchemes": {
                "bearerAuth": {
                    "type": "http",
                    "scheme": "bearer",
                    "bearerFormat": "JWT",
                }
            },
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--services-root",
        type=Path,
        default=Path("../omnicloud-services"),
        help="Path to the omnicloud-services checkout",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("static/openapi"),
        help="Directory for generated JSON files",
    )
    args = parser.parse_args()

    services_root = args.services_root.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    for name, config in EXPORTS.items():
        project = services_root / "services" / config["project"]
        schema = load_schema(project, config["module"])
        output = customer_subset(schema, config)
        (args.output / f"{name}.json").write_text(
            json.dumps(output, indent=2, sort_keys=True) + "\n"
        )


if __name__ == "__main__":
    main()
