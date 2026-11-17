import json

import httpx
import pytest

from omnicloud_cli.customer_controller import CustomerControllerClient


@pytest.mark.asyncio
async def test_ai_models_uses_the_gateway_with_the_access_token():
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"data": [{"id": "qwen2.5-vl-3b-instruct"}]})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://api.dphi.space"
    ) as http_client:
        result = await CustomerControllerClient(
            http_client, access_token="tenant-token"
        ).ai_models()

    assert result == {"data": [{"id": "qwen2.5-vl-3b-instruct"}]}
    assert requests[0].method == "GET"
    assert requests[0].url.path == "/vllm/v1/models"
    assert requests[0].headers["Authorization"] == "Bearer tenant-token"


@pytest.mark.asyncio
async def test_ai_chat_posts_an_openai_compatible_request():
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "works"}}]}
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://api.dphi.space"
    ) as http_client:
        result = await CustomerControllerClient(
            http_client, access_token="tenant-token"
        ).ai_chat(
            model="qwen2.5-vl-3b-instruct",
            messages=[{"role": "user", "content": "Say hello"}],
            temperature=0.2,
            max_tokens=64,
        )

    assert result == {"choices": [{"message": {"content": "works"}}]}
    assert requests[0].url.path == "/vllm/v1/chat/completions"
    assert requests[0].headers["Authorization"] == "Bearer tenant-token"
    assert requests[0].extensions["timeout"] == {
        "connect": 300.0,
        "read": 300.0,
        "write": 300.0,
        "pool": 300.0,
    }
    assert json.loads(requests[0].content) == {
        "model": "qwen2.5-vl-3b-instruct",
        "messages": [{"role": "user", "content": "Say hello"}],
        "temperature": 0.2,
        "max_tokens": 64,
        "stream": False,
    }


@pytest.mark.asyncio
async def test_ai_client_honors_a_customer_supplied_inference_endpoint():
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"data": []})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="https://api.dphi.space/customer-controller",
    ) as http_client:
        await CustomerControllerClient(
            http_client,
            access_token="tenant-token",
            ai_base_url="https://inference.example",
        ).ai_models()

    assert requests[0].url == "https://inference.example/v1/models"
