import httpx
import pytest

from omnicloud_cli.billing_manager import BillingManagerClient


@pytest.mark.asyncio
async def test_billing_reads_use_public_gateway_and_no_caller_selected_tenant():
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"observedQuantity": "123.450000000000000001"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="https://api.dphi.space/billing-manager/",
    ) as http_client:
        client = BillingManagerClient(http_client, access_token="tenant-token")
        results = [
            await client.get_control(),
            await client.get_plan(),
            await client.get_current_usage(),
            await client.get_current_statement(),
            await client.list_statements(limit=10, cursor="next"),
            await client.get_statement("statement-1"),
        ]

    assert [request.url.path for request in requests] == [
        "/billing-manager/api/v1/control-status",
        "/billing-manager/api/v1/plan",
        "/billing-manager/api/v1/usage",
        "/billing-manager/api/v1/statement",
        "/billing-manager/api/v1/statements",
        "/billing-manager/api/v1/statements/statement-1",
    ]
    assert requests[4].url.query == b"limit=10&cursor=next"
    assert all(request.method == "GET" for request in requests)
    assert all(
        request.headers["Authorization"] == "Bearer tenant-token"
        for request in requests
    )
    assert all("tenant" not in request.url.query.decode() for request in requests)
    assert all(
        result["observedQuantity"] == "123.450000000000000001" for result in results
    )


@pytest.mark.asyncio
async def test_billing_client_refreshes_once_after_unauthorized_response():
    tokens: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        token = request.headers["Authorization"]
        tokens.append(token)
        if token == "Bearer old-token":
            return httpx.Response(401)
        return httpx.Response(200, json={"planVersionId": "plan-1"})

    async def refresh() -> str:
        return "new-token"

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://billing.example/"
    ) as http_client:
        client = BillingManagerClient(
            http_client, access_token="old-token", refresh_access_token=refresh
        )
        assert await client.get_plan() == {"planVersionId": "plan-1"}
        assert await client.get_plan() == {"planVersionId": "plan-1"}

    assert tokens == ["Bearer old-token", "Bearer new-token", "Bearer new-token"]


@pytest.mark.asyncio
async def test_billing_client_surfaces_backend_errors():
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"detail": "Billing Reader required"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://billing.example/"
    ) as http_client:
        with pytest.raises(httpx.HTTPStatusError) as error:
            await BillingManagerClient(http_client, access_token="token").get_plan()

    assert error.value.response.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("schema_version", [None, 2])
async def test_cli_closed_statement_preserves_hash_precision_and_correction_provenance(
    monkeypatch,
    schema_version,
):
    import io
    import json

    from rich.console import Console

    from omnicloud_cli import command_line

    document = {
        "statementId": "revision-2",
        "revision": 2,
        "contentHash": "a" * 64,
        "tenantId": "tenant-a",
        "status": "closed",
        "meters": [{"meter": "cpu", "observedQuantity": "1.000000000000000001"}],
        "computeReservations": [
            {
                "reservationId": "pod-uid",
                "status": "released",
                "uncertain": False,
                "corrections": [
                    {
                        "actorSubject": "operator",
                        "reason": "Recovered release",
                        "evidence": "incident/336",
                        "ratingRevisionId": "rating-2",
                    }
                ],
            }
        ],
        "storageReservations": [
            {"reservationId": "volume-uid", "observedQuantity": "120"}
        ],
    }

    if schema_version:
        document.update(
            schemaVersion=schema_version,
            provenance={
                "ratingHistory": {
                    "periodStartsAt": "2024-01-01T00:00:00Z",
                    "throughRatingVersion": 2,
                    "throughRatingRevisionId": "rating-2",
                }
            },
        )
    else:
        document["ratingRevisions"] = [{"ratingVersion": 2}]

    async def handler(request):
        assert request.url.path == "/billing-manager/api/v1/statements/revision-2"
        assert request.method == "GET"
        return httpx.Response(200, json=document)

    output = io.StringIO()
    monkeypatch.setattr(
        command_line, "console", Console(file=output, force_terminal=False, width=240)
    )
    args = command_line._command_parser().parse_args(
        ["bl", "s", "get", "revision-2", "--verbose"]
    )
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="https://api.dphi.space/billing-manager/",
    ) as http_client:
        client = BillingManagerClient(http_client, access_token="reader")
        result = await command_line._execute(None, args, billing_client=client)
    command_line._render_billing(result, args, as_json=True)
    assert json.loads(output.getvalue()) == document
    output.seek(0)
    output.truncate()
    command_line._render_billing(result, args, as_json=False)
    rendered = output.getvalue()
    assert "Content Hash" in rendered and "Revision" in rendered
    assert "Recovered release" in rendered and "incident/336" in rendered
    assert "Compute Reservations" in rendered and "Storage Reservations" in rendered
