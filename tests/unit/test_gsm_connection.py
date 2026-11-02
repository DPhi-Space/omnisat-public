import ssl

import httpx
import pytest

from omnicloud_cli.gsm_connection import GSMTransport


async def transport(mode="realistic", timeout=0.01, state="unknown"):
    result = GSMTransport("http://gsm", mode, timeout, ssl.create_default_context())
    await result.status_client.aclose()
    result.status_client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json={"connection": state})
        )
    )
    return result


@pytest.mark.asyncio
async def test_timeout_does_not_dispatch():
    result = await transport()
    calls = []
    result.transport = httpx.MockTransport(lambda r: calls.append(r))
    try:
        with pytest.raises(RuntimeError, match="Command not sent"):
            await result.handle_async_request(
                httpx.Request(
                    "POST", "http://gsm/customer-controller/api", content=b"body"
                )
            )
        assert calls == []
    finally:
        await result.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error, message",
    [
        (httpx.ConnectError, "Command not sent"),
        (httpx.ReadError, "Outcome unknown"),
        (httpx.WriteTimeout, "Outcome unknown"),
    ],
)
async def test_no_replay_after_transport_failure(error, message):
    result = await transport(state="connected")
    calls = []

    def fail(request):
        calls.append(request)
        raise error("secret")

    result.transport = httpx.MockTransport(fail)
    try:
        with pytest.raises(RuntimeError, match=message):
            await result.handle_async_request(
                httpx.Request(
                    "POST", "http://gsm/customer-controller/api", content=b"body"
                )
            )
        assert len(calls) == 1
    finally:
        await result.aclose()


@pytest.mark.asyncio
async def test_definite_permission_rejection_is_preserved_and_dev_bypasses_waiting():
    result = await transport(mode="dev")
    result.transport = httpx.MockTransport(
        lambda r: httpx.Response(
            403, headers={"X-GSM-Dispatch": "not-sent"}, json={"detail": "forbidden"}
        )
    )
    try:
        response = await result.handle_async_request(
            httpx.Request("GET", "http://gsm/customer-controller/api")
        )
        assert response.status_code == 403
        assert await response.aread() == b'{"detail":"forbidden"}'
    finally:
        await result.aclose()


@pytest.mark.asyncio
async def test_response_body_loss_is_unknown():
    result = await transport(mode="dev")

    class Lost(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"partial"
            raise httpx.ReadError("secret")

    result.transport = httpx.MockTransport(lambda r: httpx.Response(200, stream=Lost()))
    try:
        response = await result.handle_async_request(
            httpx.Request("POST", "http://gsm/customer-controller/api")
        )
        with pytest.raises(RuntimeError, match="Outcome unknown"):
            await response.aread()
    finally:
        await result.aclose()
