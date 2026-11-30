import asyncio
import ssl
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest
from test_pass_predictions import forecast

from omnicloud_cli import command_line as cli
from omnicloud_cli import command_queue
from omnicloud_cli.gsm_connection import GSMStatus
from omnicloud_cli.keycloak_auth import AuthenticationError
from omnicloud_cli.public_login import PublicLogin


@pytest.mark.parametrize("rejected", [False, True])
async def test_authentication_precedes_workspace_and_session_is_reused(
    monkeypatch, rejected
):
    events = []
    clients = (SimpleNamespace(access_token="public-access"), object())

    @asynccontextmanager
    async def session(*args, **kwargs):
        events.append("login")
        if rejected:
            raise AuthenticationError("Credentials rejected")
        try:
            yield clients
        finally:
            events.append("closed")

    async def prompt(options, status, transport, session_options):
        assert session_options["authenticated_clients"] is clients
        assert status.credentials() == ("public-access", None)
        assert events == ["login"]
        events.append("workspace")

    monkeypatch.setattr(cli, "_session", session)
    import omnicloud_cli.command_queue as queue

    monkeypatch.setattr(queue, "queue_prompt", prompt)
    args = SimpleNamespace(
        gsm_url="https://ground.test",
        mode="real",
        command=None,
        username=None,
        tenant=None,
        insecure=False,
        connection_timeout=None,
        request_timeout=15,
    )
    if rejected:
        with pytest.raises(AuthenticationError):
            await cli._run_session(args, status=SimpleNamespace())
        assert events == ["login"]
    else:
        assert await cli._run_session(args, status=SimpleNamespace()) == 0
        assert events == ["login", "workspace", "closed"]


@pytest.mark.parametrize("peer_rejection", [401, 302])
async def test_idle_real_workspace_recovers_when_all_status_reads_reject_token(
    monkeypatch, tmp_path, peer_rejection
):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(PublicLogin, "read", lambda self: "fixture-refresh")
    monkeypatch.setattr(PublicLogin, "save", lambda self, token: None)
    sign_in_requests = []
    rejected = set()
    all_status_reads_started = asyncio.Event()
    expired = False

    async def respond(request):
        path = request.url.path
        if path.endswith("/openid-connect/token"):
            token = "renewed" if expired else "initial"
            sign_in_requests.append(token)
            return httpx.Response(200, json={"access_token": token})
        if expired and request.headers["Authorization"] == "Bearer initial":
            rejected.add(path)
            if len(rejected) == 3:
                all_status_reads_started.set()
            await asyncio.wait_for(all_status_reads_started.wait(), timeout=2)
            return httpx.Response(401 if path == "/gsm/status" else peer_rejection)
        assert request.headers["Authorization"] == (
            "Bearer renewed" if expired else "Bearer initial"
        )
        if path == "/gsm/status":
            connection = "disconnected" if expired else "connected"
            return httpx.Response(200, json={"connection": connection})
        if path == "/gsm/telemetry/orbit":
            return httpx.Response(
                200,
                json={
                    "status": "current",
                    "observation": {
                        "run_id": "fixture",
                        "simulation_time": (
                            "2026-11-11T14:05:00Z"
                            if expired
                            else "2026-11-11T14:00:00Z"
                        ),
                    },
                },
            )
        assert path.startswith("/gsm/predictions/passes")
        return httpx.Response(200, json=forecast())

    http_client = httpx.AsyncClient

    def mock_client(*args, **kwargs):
        if kwargs.get("transport") is None:
            kwargs["transport"] = httpx.MockTransport(respond)
        return http_client(*args, **kwargs)

    async def prompt(options, status, transport, session_options):
        nonlocal expired
        queue = command_queue.CommandQueue(
            options, status, transport, session_options, lambda message: None
        )
        async with httpx.AsyncClient() as http:
            await status.poll_once()
            await queue.clock.poll(http)
            await queue.predictions.poll(http)
            assert status.connection == "connected"
            assert queue.clock.label() == "SIM 11-11 14:00 UTC"
            assert queue.predictions.value == forecast()
            expired = True
            await asyncio.gather(
                status.poll_once(), queue.clock.poll(http), queue.predictions.poll(http)
            )
            if peer_rejection == 302:
                # The clock and forecast will use the renewed token on their next poll.
                await queue.clock.poll(http)
                await queue.predictions.poll(http)
        assert rejected == {
            "/gsm/status",
            "/gsm/telemetry/orbit",
            "/gsm/predictions/passes",
        }
        assert status.connection == "disconnected"
        assert queue.clock.label() == "SIM 11-11 14:05 UTC"
        assert queue.predictions.value == forecast()
        assert not queue.records

    monkeypatch.setattr(httpx, "AsyncClient", mock_client)
    monkeypatch.setattr(command_queue, "queue_prompt", prompt)
    args = SimpleNamespace(
        gsm_url="https://ground.test",
        mode="real",
        command=None,
        username=None,
        tenant=None,
        insecure=False,
        connection_timeout=None,
        request_timeout=15,
    )
    status = GSMStatus(args.gsm_url, args.mode, ssl.create_default_context())
    try:
        assert await cli._run_session(args, status=status) == 0
        assert sign_in_requests == ["initial", "renewed"]
    finally:
        await status.client.aclose()
