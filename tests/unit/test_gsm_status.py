import asyncio
import ssl

import httpx
import pytest
from prompt_toolkit import PromptSession
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from omnicloud_cli import command_line
from omnicloud_cli.gsm_connection import GSMStatus


@pytest.mark.asyncio
async def test_status_changes_unavailability_and_recovery():
    replies = iter(
        [
            httpx.Response(200, json={"connection": "connected"}),
            httpx.Response(200, json={"connection": "disconnected"}),
            httpx.Response(200, json={"connection": "unknown"}),
            httpx.Response(200, json={"connection": "invalid"}),
            httpx.Response(200, json={"connection": "connected"}),
        ]
    )
    status = GSMStatus("http://gsm", "dev", ssl.create_default_context())
    status.access_token = lambda: "public-token"
    await status.client.aclose()
    status.client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: next(replies))
    )
    changes = []
    status.invalidate = lambda: changes.append(status.connection)
    try:
        for _ in range(5):
            await status.poll_once()
        assert changes == [
            "connected",
            "disconnected",
            "unknown",
            "GSM unreachable",
            "connected",
        ]
        assert status.label() == "DEV  | GEO ISL  ●"
    finally:
        await status.client.aclose()


@pytest.mark.asyncio
async def test_status_handles_transport_failure():
    def fail(request):
        raise httpx.ConnectError("private detail", request=request)

    status = GSMStatus("http://gsm", "dev", ssl.create_default_context())
    status.access_token = lambda: "public-token"
    await status.client.aclose()
    status.client = httpx.AsyncClient(transport=httpx.MockTransport(fail))
    try:
        await status.poll_once()
        assert status.connection == "GSM unreachable"
    finally:
        await status.client.aclose()


@pytest.mark.asyncio
async def test_interactive_status_update_preserves_input(monkeypatch):
    status = GSMStatus("http://gsm", "dev", ssl.create_default_context())
    with create_pipe_input() as pipe:
        session = PromptSession(input=pipe, output=DummyOutput())
        monkeypatch.setattr(command_line, "PromptSession", lambda **kwargs: session)
        task = asyncio.create_task(command_line._prompt(object(), gsm_status=status))
        try:
            pipe.send_text("qu")
            for _ in range(100):
                if session.default_buffer.text == "qu":
                    break
                await asyncio.sleep(0.01)
            assert session.default_buffer.text == "qu"
            status.connection = "connected"
            status.invalidate()
            pipe.send_text("it\n")
            await asyncio.wait_for(task, 2)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await status.client.aclose()
