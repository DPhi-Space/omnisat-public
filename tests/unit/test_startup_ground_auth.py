from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from omnicloud_cli import command_line as cli
from omnicloud_cli.keycloak_auth import AuthenticationError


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
        assert status.access_token() == "public-access"
        assert events == ["login"]
        events.append("workspace")

    monkeypatch.setattr(cli, "_session", session)
    import omnicloud_cli.command_queue as queue

    monkeypatch.setattr(queue, "queue_prompt", prompt)
    args = SimpleNamespace(
        gsm_url="https://ground.test",
        mode="realistic",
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
