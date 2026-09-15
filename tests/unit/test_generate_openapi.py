import runpy
from pathlib import Path

customer_subset = runpy.run_path(
    Path(__file__).parents[2] / "scripts/generate_openapi.py"
)["customer_subset"]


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
