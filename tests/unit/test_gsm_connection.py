import asyncio
import ssl

import httpx
import pytest

from omnicloud_cli.gsm_connection import (
    DevModeForbiddenError,
    GSMTransport,
    OperationContext,
)


async def test_concurrent_operation_contexts_keep_routes_and_cancellation_isolated():
    result = await transport(state="connected")
    entered, release = asyncio.Event(), asyncio.Event()
    routes = []

    async def respond(request):
        routes.append(request.headers["X-GSM-Mode"])
        entered.set()
        await release.wait()
        return httpx.Response(200, content=b"ok")

    result.transport = httpx.MockTransport(respond)
    first = OperationContext("dev", 10)
    second = OperationContext("realistic", 20)

    async def send():
        with result.operation(first):
            response = await result.handle_async_request(
                httpx.Request("GET", "http://gsm/api")
            )
            await response.aclose()

    task = asyncio.create_task(send())
    try:
        await entered.wait()
        with result.operation(second):
            assert result.cancel_before_dispatch()
            assert result.remaining == 20
        assert first.service_started and not first.command_canceled
        assert second.command_canceled and not second.service_started
        release.set()
        await task
        assert routes == ["dev"]
        assert first.dispatched == 1 and second.dispatched == 0
        assert result.mode == "realistic"
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
        await result.aclose()


async def transport(mode="realistic", timeout=0.01, state="unknown"):
    result = GSMTransport("http://gsm", mode, timeout, ssl.create_default_context())
    await result.status_client.aclose()
    result.status_client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json={"connection": state})
        )
    )
    return result


async def test_concurrent_wait_budgets_do_not_block_dev_operation():
    result = await transport()
    calls = []

    def respond(request):
        calls.append(request.headers["X-GSM-Mode"])
        return httpx.Response(200, content=b"ok")

    result.transport = httpx.MockTransport(respond)
    waiting = OperationContext("realistic", 0.01)
    ready = OperationContext("dev", 20)

    async def send(context):
        with result.operation(context):
            response = await result.handle_async_request(
                httpx.Request("GET", "http://gsm/api")
            )
            await response.aclose()

    try:
        outcomes = await asyncio.gather(
            send(waiting), send(ready), return_exceptions=True
        )
        assert isinstance(outcomes[0], RuntimeError)
        assert outcomes[1] is None
        assert waiting.remaining <= 0 and ready.remaining == 20
        assert calls == ["dev"]
    finally:
        await result.aclose()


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
