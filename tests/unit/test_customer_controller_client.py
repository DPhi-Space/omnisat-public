import json
from pathlib import Path

import httpx
import pytest

from omnicloud_cli.customer_controller import CustomerControllerClient


@pytest.mark.asyncio
async def test_client_lists_workloads_through_the_customer_gateway():
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert (
            request.url == "https://api.dphi.space/customer-controller/api/v1/workloads"
        )
        assert request.headers["Authorization"] == "Bearer tenant-token"
        return httpx.Response(200, json=[])

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="https://api.dphi.space/customer-controller/",
    ) as http_client:
        result = await CustomerControllerClient(
            http_client, access_token="tenant-token"
        ).list_definitions()

    assert result == []


@pytest.mark.asyncio
async def test_client_deletes_definition_through_the_customer_gateway():
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "DELETE"
        assert request.url.path == "/customer-controller/api/v1/workloads/saved"
        assert request.headers["Authorization"] == "Bearer tenant-token"
        assert request.content == b""
        return httpx.Response(204)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="https://api.dphi.space/customer-controller/",
    ) as http_client:
        result = await CustomerControllerClient(
            http_client, access_token="tenant-token"
        ).delete_definition("saved")

    assert result == {"name": "saved", "status": "Deleted"}


@pytest.mark.asyncio
async def test_client_lists_eligible_storage_volumes():
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://controller.example/api/v1/storage/pvcs"
        return httpx.Response(200, json={"items": [{"name": "default"}]})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://controller.example"
    ) as http_client:
        result = await CustomerControllerClient(
            http_client, access_token="tenant-token"
        ).list_storage_pvcs()

    assert result == {"items": [{"name": "default"}]}


@pytest.mark.asyncio
async def test_client_storage_volume_lifecycle_preserves_response_fields():
    volume = {
        "name": "datasets",
        "requestedSize": "1Gi",
        "capacity": "1Gi",
        "phase": "Bound",
        "accessPhase": "Ready",
        "storageClass": "shared",
        "ownership": "customer",
        "deleting": False,
        "createdAt": "2026-10-01T00:00:00Z",
        "directoryName": "tenant-datasets",
    }
    deleted = {"name": "datasets", "phase": "Deleting", "deleting": True}
    summary = {
        "activeRequestedBytes": 1073741824,
        "activeRequestedSize": "1Gi",
        "quotaUsedBytes": 2147483648,
        "quotaUsedSize": "2Gi",
        "activeVolumeCount": 1,
        "terminatingVolumeCount": 1,
        "limits": {"minimumVolumeSize": "1Mi", "maximumVolumeSize": "5Gi"},
    }
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.headers["Authorization"] == "Bearer tenant-token"
        assert "Idempotency-Key" not in request.headers
        assert not request.url.query
        if request.method == "POST":
            assert request.url == "https://controller.example/api/v1/storage/volumes"
            assert json.loads(request.content) == {"name": "datasets", "size": "1Gi"}
            return httpx.Response(201, json=volume)
        assert request.content == b""
        if request.method == "DELETE":
            assert request.url == (
                "https://controller.example/api/v1/storage/volumes/datasets"
            )
            return httpx.Response(202, json=deleted)
        assert request.method == "GET"
        if request.url.path.endswith("/summary"):
            assert request.url == "https://controller.example/api/v1/storage/summary"
            return httpx.Response(200, json=summary)
        assert request.url == (
            "https://controller.example/api/v1/storage/volumes/datasets"
        )
        return httpx.Response(200, json=volume)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://controller.example"
    ) as http_client:
        client = CustomerControllerClient(http_client, access_token="tenant-token")
        assert await client.create_storage_volume("datasets", "1Gi") == volume
        assert await client.get_storage_volume("datasets") == volume
        assert await client.delete_storage_volume("datasets") == deleted
        assert await client.get_storage_summary() == summary

    assert [request.method for request in requests] == ["POST", "GET", "DELETE", "GET"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("limit", "cursor", "query"),
    [
        (None, None, ""),
        (10, None, "?limit=10"),
        (None, "opaque+/=", "?cursor=opaque%2B%2F%3D"),
        (2, "next", "?limit=2&cursor=next"),
        (0, "", "?limit=0&cursor="),
    ],
)
async def test_client_lists_storage_volumes_with_optional_pagination(
    limit, cursor, query
):
    page = {
        "items": [{"name": "datasets", "phase": "Pending", "accessPhase": "Pending"}],
        "nextCursor": "later",
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert (
            request.url == f"https://controller.example/api/v1/storage/volumes{query}"
        )
        assert request.content == b""
        assert request.headers["Authorization"] == "Bearer tenant-token"
        assert "Idempotency-Key" not in request.headers
        return httpx.Response(200, json=page)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://controller.example"
    ) as http_client:
        result = await CustomerControllerClient(
            http_client, access_token="tenant-token"
        ).list_storage_volumes(limit=limit, cursor=cursor)

    assert result == page


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [201, 401])
async def test_client_storage_creation_refreshes_once_preserving_mutation(status):
    requests: list[httpx.Request] = []
    refreshes = 0
    payload = {"name": "datasets", "size": "1024Mi"}
    response_body = {"name": "datasets", "phase": "Pending", "accessPhase": "Pending"}

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.method == "POST"
        assert request.url == "https://controller.example/api/v1/storage/volumes"
        assert not request.url.query
        assert json.loads(request.content) == payload
        assert "Idempotency-Key" not in request.headers
        return httpx.Response(401 if len(requests) == 1 else status, json=response_body)

    async def refresh() -> str:
        nonlocal refreshes
        refreshes += 1
        return "refreshed-token"

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://controller.example"
    ) as http_client:
        client = CustomerControllerClient(
            http_client, access_token="expired-token", refresh_access_token=refresh
        )
        if status == 401:
            with pytest.raises(httpx.HTTPStatusError) as error:
                await client.create_storage_volume(**payload)
            assert error.value.response.status_code == 401
        else:
            assert await client.create_storage_volume(**payload) == response_body
        assert client.access_token == "refreshed-token"

    assert refreshes == 1
    assert len(requests) == 2
    assert [request.headers["Authorization"] for request in requests] == [
        "Bearer expired-token",
        "Bearer refreshed-token",
    ]
    assert requests[0].content == requests[1].content


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "args", "status"),
    [
        ("create_storage_volume", ("datasets", "bad-size"), 400),
        ("create_storage_volume", ("datasets", "1Gi"), 403),
        ("create_storage_volume", ("datasets", "1Gi"), 409),
        ("get_storage_volume", ("datasets",), 404),
        ("get_storage_volume", ("datasets",), 503),
        ("list_storage_volumes", (), 400),
        ("delete_storage_volume", ("datasets",), 409),
        ("get_storage_summary", (), 503),
        ("get_storage_summary", (), 401),
    ],
)
async def test_client_storage_errors_preserve_response_and_correlation(
    method, args, status
):
    requests = 0
    refreshes = 0
    body = {"detail": "Storage request rejected", "references": ["workload/report"]}

    async def handler(_: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(
            status, json=body, headers={"X-Correlation-ID": "storage-error"}
        )

    async def refresh() -> str:
        nonlocal refreshes
        refreshes += 1
        return "refreshed-token"

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://controller.example"
    ) as http_client:
        client = CustomerControllerClient(
            http_client,
            access_token="tenant-token",
            refresh_access_token=refresh if status != 401 else None,
        )
        with pytest.raises(httpx.HTTPStatusError) as error:
            await getattr(client, method)(*args)

    assert error.value.response.status_code == status
    assert error.value.response.json() == body
    assert error.value.response.headers["X-Correlation-ID"] == "storage-error"
    assert requests == 1
    assert refreshes == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["create", "update", "run"])
async def test_client_preserves_workload_mounts_in_input_paths(operation):
    spec = {
        "components": [
            {
                "name": "worker",
                "mode": "job",
                "mounts": [
                    {"volume": "datasets"},
                    {"volume": "outputs"},
                ],
            },
            {"name": "legacy", "mode": "job"},
        ]
    }
    original = json.loads(json.dumps(spec))
    payload = {"spec": original}
    if operation == "create":
        payload["name"] = "report"

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == ("PUT" if operation == "update" else "POST")
        assert request.url == (
            "https://controller.example/api/v1/workloads/report"
            if operation == "update"
            else "https://controller.example/api/v1/workloads"
        )
        assert json.loads(request.content) == payload
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://controller.example"
    ) as http_client:
        client = CustomerControllerClient(http_client, access_token="tenant-token")
        if operation == "create":
            result = await client.create_definition(
                "report", spec=spec, idempotency_key="key"
            )
        elif operation == "update":
            result = await client.update_definition("report", spec=spec)
        else:
            result = await client.start_ad_hoc_run(spec=spec, idempotency_key="key")

    assert result == payload
    assert spec == original


@pytest.mark.asyncio
async def test_client_sends_workload_and_build_requests_with_idempotency_keys():
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(202, json={"phase": "Pending"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://controller.example"
    ) as http_client:
        client = CustomerControllerClient(http_client, access_token="tenant-token")
        await client.start_run("report", idempotency_key="run-key")
        await client.create_definition(
            "report", spec={"components": []}, idempotency_key="definition-key"
        )
        await client.start_ad_hoc_run(
            spec={"components": []}, idempotency_key="ad-hoc-key"
        )
        await client.create_build(
            request={"image": {"repository": "demo", "tag": "v1"}},
            idempotency_key="build-key",
        )

    assert [request.url.path for request in requests] == [
        "/api/v1/workloads/report/run",
        "/api/v1/workloads",
        "/api/v1/workloads",
        "/api/v1/builds",
    ]
    assert [request.headers["Idempotency-Key"] for request in requests] == [
        "run-key",
        "definition-key",
        "ad-hoc-key",
        "build-key",
    ]
    assert json.loads(requests[1].content) == {
        "name": "report",
        "spec": {"components": []},
    }


@pytest.mark.asyncio
async def test_client_preserves_pagination_and_repeated_phase_filters():
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == (
            "https://controller.example/api/v1/builds?limit=1&cursor=next"
            "&phase=Succeeded&phase=Failed"
        )
        return httpx.Response(200, json={"builds": [{"buildId": "build-123"}]})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://controller.example"
    ) as http_client:
        result = await CustomerControllerClient(
            http_client, access_token="tenant-token"
        ).list_builds(limit=1, cursor="next", phases=["Succeeded", "Failed"])

    assert result == {"builds": [{"buildId": "build-123"}]}


@pytest.mark.asyncio
async def test_client_preserves_run_filters_and_log_pagination():
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/logs"):
            assert request.url == (
                "https://controller.example/api/v1/workloads/runs/run-123/logs"
                "?componentName=worker&limit=20&cursor=next"
            )
            return httpx.Response(200, json={"logs": [], "nextCursor": "later"})
        assert request.url == (
            "https://controller.example/api/v1/workloads/runs?limit=1&cursor=next"
            "&phase=Running&phase=Failing"
        )
        return httpx.Response(200, json={"runs": [{"runId": "run-123"}]})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://controller.example"
    ) as http_client:
        client = CustomerControllerClient(http_client, access_token="tenant-token")
        runs = await client.list_active_runs(
            limit=1, cursor="next", phases=["Running", "Failing"]
        )
        logs = await client.get_logs(
            "run-123", component_name="worker", limit=20, cursor="next"
        )

    assert runs == {"runs": [{"runId": "run-123"}]}
    assert logs["nextCursor"] == "later"


@pytest.mark.asyncio
async def test_client_uses_lifecycle_and_log_routes():
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer tenant-token"
        responses = {
            "/api/v1/workloads/runs/run-123": {"runId": "run-123"},
            "/api/v1/workloads/runs/run-123/cancel": {"phase": "Canceling"},
            "/api/v1/builds/build-123": {"buildId": "build-123"},
            "/api/v1/builds/build-123/cancel": {"phase": "Canceling"},
            "/api/v1/workloads/runs/run-123/logs": {"logs": []},
            "/api/v1/builds/build-123/logs": {"logs": []},
            "/api/v1/images": {"artifacts": []},
        }
        assert request.url.path in responses
        return httpx.Response(
            202 if request.method == "POST" else 200, json=responses[request.url.path]
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://controller.example"
    ) as http_client:
        client = CustomerControllerClient(http_client, access_token="tenant-token")
        assert await client.get_run("run-123") == {"runId": "run-123"}
        assert await client.cancel_run("run-123") == {"phase": "Canceling"}
        assert await client.get_build("build-123") == {"buildId": "build-123"}
        assert await client.cancel_build("build-123") == {"phase": "Canceling"}
        assert await client.get_logs(
            "run-123", component_name="worker", limit=20, cursor="next"
        ) == {"logs": []}
        assert await client.get_build_logs("build-123", limit=20, cursor="next") == {
            "logs": []
        }
        assert await client.list_images(repository="vision/model", limit=25) == {
            "artifacts": []
        }


@pytest.mark.asyncio
async def test_client_retrieves_and_updates_a_workload_definition():
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer tenant-token"
        assert request.url == "https://controller.example/api/v1/workloads/report"
        if request.method == "GET":
            return httpx.Response(200, json={"name": "report", "revision": 1})
        assert json.loads(request.content) == {
            "spec": {"components": [{"name": "report", "mode": "job"}]}
        }
        return httpx.Response(200, json={"name": "report", "revision": 2})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://controller.example"
    ) as http_client:
        client = CustomerControllerClient(http_client, access_token="tenant-token")
        definition = await client.get_definition("report")
        updated = await client.update_definition(
            "report", spec={"components": [{"name": "report", "mode": "job"}]}
        )

    assert definition["revision"] == 1
    assert updated["revision"] == 2


@pytest.mark.asyncio
async def test_client_refreshes_once_after_an_unauthorized_response():
    requests = 0

    async def handler(_: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(401 if requests == 1 else 200, json=[])

    async def refresh() -> str:
        return "refreshed-token"

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://controller.example"
    ) as http_client:
        result = await CustomerControllerClient(
            http_client,
            access_token="expired-token",
            refresh_access_token=refresh,
        ).list_definitions()

    assert result == []
    assert requests == 2


@pytest.mark.asyncio
async def test_storage_listing_uses_downlink_gateway_and_validates_depth():
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == (
            "https://downlink.example/api/v1/files/datasets"
            "?path=mission%2Fimages&depth=2&breadthFirst=true"
        )
        return httpx.Response(200, json={"files": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = CustomerControllerClient(
            http_client,
            access_token="tenant-token",
            downlink_base_url="https://downlink.example",
        )
        assert await client.list_files("datasets", path="mission/images", depth=2) == {
            "files": []
        }
        with pytest.raises(ValueError, match="between 0 and 32"):
            await client.list_files("datasets", depth=33)


@pytest.mark.asyncio
async def test_storage_listing_defaults_to_breadth_first_and_can_be_depth_first():
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"files": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = CustomerControllerClient(
            http_client,
            access_token="tenant-token",
            downlink_base_url="https://downlink.example",
        )
        await client.list_files("default")
        await client.list_files("default", breadth_first=False)

    assert [str(request.url) for request in requests] == [
        "https://downlink.example/api/v1/files/default?depth=3&breadthFirst=true",
        "https://downlink.example/api/v1/files/default?depth=3&breadthFirst=false",
    ]


@pytest.mark.asyncio
async def test_storage_transfers_are_relative_and_downlinks_are_atomic(tmp_path: Path):
    source = tmp_path / "input.bin"
    source.write_bytes(b"input")
    destination = tmp_path / "result" / "output.bin"

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer tenant-token"
        if request.method == "PUT":
            assert request.url.path == "/api/v1/files/default/data/input.bin"
            assert await request.aread() == b"input"
            return httpx.Response(204)
        assert request.url.path == "/api/v1/files/default/data/output.bin"
        return httpx.Response(200, content=b"output")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = CustomerControllerClient(
            http_client,
            access_token="tenant-token",
            downlink_base_url="https://downlink.example",
        )
        upload = await client.uplink_file("default", source, "data/input.bin")
        download = await client.downlink_file("default", "data/output.bin", destination)
        for unsafe_path in ("", ".", "./", "../outside"):
            with pytest.raises(ValueError, match="relative path"):
                await client.uplink_file("default", source, unsafe_path)

    assert upload["bytes"] == 5
    assert download["bytes"] == 6
    assert destination.read_bytes() == b"output"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("remote_path", "expected_path"),
    [("a/.", "a"), ("./a", "a"), ("dir/./file.bin", "dir/file.bin")],
)
async def test_storage_paths_with_harmless_dot_segments_are_normalized(
    tmp_path: Path, remote_path: str, expected_path: str
):
    source = tmp_path / "source.bin"
    source.write_bytes(b"content")
    seen: list[httpx.URL] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url)
        return httpx.Response(204)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        await CustomerControllerClient(
            http_client,
            access_token="tenant-token",
            downlink_base_url="https://downlink.example",
        ).uplink_file("default", source, remote_path)

    assert (
        str(seen[0]) == f"https://downlink.example/api/v1/files/default/{expected_path}"
    )
