import json
import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
exporter = runpy.run_path(ROOT / "scripts/generate_openapi.py")
customer_subset = exporter["customer_subset"]
STORAGE_ROUTES = {
    "/api/v1/storage/pvcs": {"get"},
    "/api/v1/storage/volumes": {"get", "post"},
    "/api/v1/storage/volumes/{name}": {"get", "delete"},
    "/api/v1/storage/summary": {"get"},
}
FILE_ROUTES = {
    "/api/v1/files/{pvc_name}": {"get"},
    "/api/v1/files/{pvc_name}/{relative_path}": {"get", "put"},
}


def test_customer_subset_filters_paths_and_unreferenced_schemas():
    schema = {
        "openapi": "3.1.0",
        "info": {"title": "example", "version": "1"},
        "paths": {
            "/api/v1/public": {
                "get": {
                    "responses": {
                        "200": {
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Public"}
                                }
                            }
                        }
                    }
                }
            },
            "/api/v1/admin": {
                "get": {
                    "responses": {
                        "200": {
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Admin"}
                                }
                            }
                        }
                    }
                }
            },
        },
        "components": {
            "schemas": {
                "Admin": {"type": "object"},
                "Child": {"type": "string"},
                "Public": {
                    "type": "object",
                    "properties": {"child": {"$ref": "#/components/schemas/Child"}},
                },
            }
        },
    }

    result = customer_subset(
        schema,
        {"prefixes": ("/api/v1/public",), "gateway": "/example"},
    )

    assert list(result["paths"]) == ["/api/v1/public"]
    assert set(result["components"]["schemas"]) == {"Child", "Public"}
    assert result["servers"] == [{"url": "https://api.dphi.space/example"}]


def test_customer_subset_includes_an_exact_path():
    schema = {
        "openapi": "3.1.0",
        "info": {"title": "example", "version": "1"},
        "paths": {
            "/api/v1/files/{name}": {
                "get": {"description": "Internal detail", "responses": {}},
                "put": {"responses": {}},
            }
        },
        "components": {"schemas": {}},
    }

    result = customer_subset(
        schema,
        {
            "prefixes": (),
            "exact": ("/api/v1/files/{name}",),
            "gateway": "/example",
            "methods": {"/api/v1/files/{name}": ("get",)},
        },
    )

    assert list(result["paths"]) == ["/api/v1/files/{name}"]
    operation = result["paths"]["/api/v1/files/{name}"]
    assert set(operation) == {"get"}
    assert "description" not in operation["get"]
    assert operation["get"]["security"] == [{"bearerAuth": []}]
    assert result["components"]["securitySchemes"]["bearerAuth"] == {
        "type": "http",
        "scheme": "bearer",
        "bearerFormat": "JWT",
    }


@pytest.mark.parametrize(
    ("name", "routes", "project", "module", "gateway"),
    [
        (
            "customer-controller",
            STORAGE_ROUTES,
            "customer-controller",
            "customer_controller.main",
            "/customer-controller",
        ),
        (
            "storage",
            FILE_ROUTES,
            "downlink-service",
            "downlink_service.main",
            "/downlink",
        ),
    ],
)
def test_storage_export_configuration(name, routes, project, module, gateway):
    config = exporter["EXPORTS"][name]
    assert config["project"] == project
    assert config["module"] == module
    assert config["gateway"] == gateway
    excluded = {
        "/api/v1/storage/admin",
        "/api/v1/storage/pvcs/{name}",
        "/api/v1/storage/volumes/{name}/resize",
        "/api/v1/storage/summary/internal",
        "/api/v1/files/internal/status",
        "/api/v1/downlink_message",
        "/api/v1/tenants",
        "/health/live",
    }
    schema = {
        "openapi": "3.1.0",
        "info": {"title": "example", "version": "1"},
        "paths": {
            path: {method: {"responses": {}} for method in exporter["HTTP_METHODS"]}
            for path in routes.keys() | excluded
        },
    }
    result = customer_subset(schema, config)
    assert {path: set(methods) for path, methods in result["paths"].items()} == routes
    assert result["servers"] == [{"url": f"https://api.dphi.space{gateway}"}]


@pytest.mark.parametrize("name", ["customer-controller", "storage", "telemetry"])
def test_checked_in_openapi_references_and_security(name):
    schema = json.loads((ROOT / "static/openapi" / f"{name}.json").read_text())
    components = schema["components"]["schemas"]
    assert exporter["referenced_schemas"](schema) <= components.keys()
    required = exporter["referenced_schemas"](schema["paths"])
    pending = list(required)
    while pending:
        for dependency in (
            exporter["referenced_schemas"](components[pending.pop()]) - required
        ):
            required.add(dependency)
            pending.append(dependency)
    assert required == components.keys()
    for operations in schema["paths"].values():
        for method in exporter["HTTP_METHODS"] & operations.keys():
            assert operations[method]["security"] == [{"bearerAuth": []}]


def test_checked_in_storage_routes_and_source():
    controller = json.loads(
        (ROOT / "static/openapi/customer-controller.json").read_text()
    )
    assert {
        path: set(methods)
        for path, methods in controller["paths"].items()
        if path.startswith("/api/v1/storage")
    } == STORAGE_ROUTES
    for path, method, status, model in (
        ("/api/v1/storage/pvcs", "get", "200", "StoragePvcPage"),
        ("/api/v1/storage/volumes", "get", "200", "StorageVolumePage"),
        ("/api/v1/storage/volumes", "post", "201", "StorageVolume"),
        ("/api/v1/storage/volumes/{name}", "get", "200", "StorageVolume"),
        ("/api/v1/storage/volumes/{name}", "delete", "202", "StorageVolumeDeletion"),
        ("/api/v1/storage/summary", "get", "200", "StorageSummary"),
    ):
        response = controller["paths"][path][method]["responses"][status]
        assert response["content"]["application/json"]["schema"] == {
            "$ref": f"#/components/schemas/{model}"
        }
    volumes = controller["paths"]["/api/v1/storage/volumes"]
    assert {parameter["name"] for parameter in volumes["get"]["parameters"]} == {
        "limit",
        "cursor",
    }
    assert volumes["post"]["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/StorageVolumeCreate"
    }
    storage = json.loads((ROOT / "static/openapi/storage.json").read_text())
    assert {
        path: set(methods) for path, methods in storage["paths"].items()
    } == FILE_ROUTES
    assert storage["servers"] == [{"url": "https://api.dphi.space/downlink"}]
    assert "downlink-service" in storage["info"]["title"]
    for value in (exporter["EXPORTS"], controller, storage):
        text = json.dumps(value)
        assert "satellite-manager" not in text
        assert "satellite_manager" not in text
        assert "https://api.dphi.space/satellite" not in text


def test_checked_in_workload_mount_schemas():
    schema = json.loads((ROOT / "static/openapi/customer-controller.json").read_text())
    components = schema["components"]["schemas"]
    component_names = exporter["referenced_schemas"](
        components["WorkloadSpec"]["properties"]["components"]
    )
    assert component_names
    for name in component_names:
        component = components[name]
        assert "mounts" not in component.get("required", [])
        mounts = next(
            item
            for item in component["properties"]["mounts"]["anyOf"]
            if item["type"] == "array"
        )
        assert mounts["maxItems"] == 5
        mount = components[mounts["items"]["$ref"].rsplit("/", 1)[-1]]
        assert set(mount["required"]) == {"volume", "path"}
        assert mount["additionalProperties"] is False
        assert mount["properties"]["volume"]["maxLength"] == 63
        assert mount["properties"]["path"]["maxLength"] == 255
