import httpx
import pytest

from omnicloud_cli.billing_manager import BillingManagerClient


@pytest.mark.asyncio
async def test_billing_reads_use_public_gateway_and_no_caller_selected_tenant():
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"charge": "123.450000000000000001"})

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
    assert all(result["charge"] == "123.450000000000000001" for result in results)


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
