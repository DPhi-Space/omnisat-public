import ssl

import httpx
import pytest

from omnicloud_cli.gsm_connection import DevModeForbiddenError, GSMTransport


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
async def test_timeout_does_not_dispatch(capsys):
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
        captured = capsys.readouterr()
        assert captured.out == captured.err == ""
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
@pytest.mark.parametrize("prior_dispatches", [0, 1])
async def test_dev_mode_refusal_is_specific_and_never_replayed(prior_dispatches):
    result = await transport(mode="dev")
    calls = []

    def refuse(request):
        calls.append(request)
        return httpx.Response(
            403,
            headers={"X-GSM-Dispatch": "not-sent"},
            json={"error_code": "dev_mode_forbidden", "detail": "private-password"},
        )

    result.transport = httpx.MockTransport(refuse)
    result.dispatched = prior_dispatches
    try:
        with pytest.raises(DevModeForbiddenError) as caught:
            await result.handle_async_request(
                httpx.Request("POST", "http://gsm/keycloak/token")
            )
        assert caught.value.retry_safe is (prior_dispatches == 0)
        assert len(calls) == 1
        assert "private-password" not in str(caught.value)
    finally:
        await result.aclose()


@pytest.mark.asyncio
async def test_forwarded_forbidden_is_not_a_ground_mode_refusal():
    result = await transport(mode="dev")
    result.transport = httpx.MockTransport(
        lambda r: httpx.Response(403, json={"error_code": "dev_mode_forbidden"})
    )
    try:
        response = await result.handle_async_request(
            httpx.Request("POST", "http://gsm/keycloak/token")
        )
        assert response.status_code == 403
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


@pytest.mark.asyncio
async def test_mode_switch_overrides_existing_session_headers_without_replay():
    result = await transport(mode="dev", state="connected")
    calls = []

    def dispatch(request):
        calls.append((request.url.path, request.headers["X-GSM-Mode"]))
        return httpx.Response(200)

    result.transport = httpx.MockTransport(dispatch)
    try:
        for mode in ("dev", "realistic", "dev"):
            result.mode = mode
            for path in ("/keycloak/token", "/customer-controller/workloads"):
                response = await result.handle_async_request(
                    httpx.Request(
                        "GET", "http://gsm" + path, headers={"X-GSM-Mode": "realistic"}
                    )
                )
                await response.aclose()
        assert [mode for _, mode in calls] == [
            "dev",
            "dev",
            "realistic",
            "realistic",
            "dev",
            "dev",
        ]
        assert len(calls) == 6
    finally:
        await result.aclose()
