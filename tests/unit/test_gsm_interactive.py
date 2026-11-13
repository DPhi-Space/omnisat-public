"""Sequential interactive commands each own their connectivity budget."""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from prompt_toolkit import PromptSession
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from test_gsm_connection import transport

from omnicloud_cli import command_line


@pytest.mark.asyncio
async def test_budget_resets_after_timeout_and_idle():
    result = await transport(timeout=0.02)
    try:
        with pytest.raises(RuntimeError, match="Command not sent"):
            await result.wait()
        result.dispatched = 2
        await result.status_client.aclose()
        result.status_client = httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json={"connection": "connected"})
            )
        )
        result.begin_command()
        await asyncio.sleep(0.03)  # Idle prompt time must not spend this budget.
        assert result.remaining == 0.02
        assert result.dispatched == 0
        await result.wait()
    finally:
        await result.aclose()


@pytest.mark.asyncio
async def test_refresh_and_operation_share_budget_and_dispatch_accounting():
    result = await transport(timeout=0.03, state="connected")
    result.transport = httpx.MockTransport(lambda _: httpx.Response(200))
    try:
        result.begin_command()
        for path in ("/keycloak/token", "/customer-controller/first"):
            response = await result.handle_async_request(
                httpx.Request("POST", "http://gsm" + path)
            )
            await response.aclose()
        assert result.dispatched == 1
        # Refresh must neither reset a depleted budget nor erase prior dispatches.
        result.remaining = 0
        with pytest.raises(RuntimeError, match="earlier requests may have executed"):
            await result.handle_async_request(
                httpx.Request("POST", "http://gsm/keycloak/token")
            )
    finally:
        await result.aclose()


@pytest.mark.asyncio
async def test_interrupted_wait_returns_to_prompt_with_new_budget(monkeypatch):
    started = asyncio.Event()
    cancelled = asyncio.Event()
    calls = []
    budget = Mock()

    async def execute(*args, **kwargs):
        calls.append(args)
        if len(calls) == 1:
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        return []

    monkeypatch.setattr(command_line, "_execute", execute)
    monkeypatch.setattr(command_line, "_render", lambda *a, **k: None)
    with create_pipe_input() as pipe:
        session = PromptSession(input=pipe, output=DummyOutput())
        monkeypatch.setattr(command_line, "PromptSession", lambda **kwargs: session)
        status = SimpleNamespace(label=lambda: "communication: disconnected")
        task = asyncio.create_task(
            command_line._prompt(object(), gsm_status=status, command_transport=budget)
        )
        try:
            pipe.send_text("storage list\n")
            await asyncio.wait_for(started.wait(), 2)
            # Simulate the installed SIGINT handler without interrupting pytest.
            import signal

            signal.getsignal(signal.SIGINT)(signal.SIGINT, None)
            await asyncio.wait_for(cancelled.wait(), 2)
            pipe.send_text("storage list\nquit\n")
            await asyncio.wait_for(task, 2)
            assert len(calls) == 2
            assert budget.begin_command.call_count == 2
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_realistic_shell_reuses_startup_login_and_cleans_status(monkeypatch):
    monkeypatch.setenv("KEYCLOAK_PASSWORD", "startup-password")
    events = []
    status = SimpleNamespace(
        run=AsyncMock(),
        client=SimpleNamespace(aclose=AsyncMock()),
        label=lambda: "communication: connected",
    )
    monkeypatch.setattr(command_line, "GSMStatus", lambda *a: status)

    clients = (object(), object())

    @asynccontextmanager
    async def session(*args, **kwargs):
        assert kwargs["password"] == "startup-password"
        events.append("login")
        yield clients
        events.append("logout")

    async def prompt(options, gsm_status, transport, session_options):
        events.append("prompt")
        assert gsm_status is status
        assert transport.dispatched == 0
        assert session_options["authenticated_clients"] is clients
        assert "password" not in session_options

    monkeypatch.setattr(command_line, "_session", session)
    from omnicloud_cli import command_queue

    monkeypatch.setattr(command_queue, "queue_prompt", prompt)
    args = SimpleNamespace(
        gsm_url="http://gsm",
        mode="realistic",
        insecure=False,
        command=None,
        username="test",
        tenant="test",
        connection_timeout=2,
        request_timeout=120,
    )
    assert await command_line._run(args) == 0
    assert events == ["login", "prompt", "logout"]
    status.client.aclose.assert_awaited_once()


@pytest.mark.asyncio
async def test_real_client_refresh_keeps_the_command_budget():
    from omnicloud_cli.customer_controller import CustomerControllerClient

    result = await transport(timeout=1, state="connected")
    paths = []
    remaining = []

    def respond(request):
        paths.append(request.url.path)
        remaining.append(result.remaining)
        if len(paths) == 1:
            return httpx.Response(401)
        return httpx.Response(200, json={"pvcs": []})

    result.transport = httpx.MockTransport(respond)
    async with httpx.AsyncClient(
        transport=result, base_url="http://gsm/customer-controller/"
    ) as http:

        async def refresh():
            await http.post("http://gsm/keycloak/token")
            return "fresh"

        client = CustomerControllerClient(
            http, access_token="expired", refresh_access_token=refresh
        )
        result.begin_command()
        assert await client.list_storage_pvcs() == {"pvcs": []}
        assert len(paths) == 3
        assert paths[1] == "/keycloak/token"
        assert remaining[0] > remaining[1] > remaining[2]
        assert result.dispatched == 1
