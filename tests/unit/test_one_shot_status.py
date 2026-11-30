import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[2] / "src"
CLI_WITH_STALLED_STATUS_DNS = """
import asyncio
import signal
import socket
import sys
import threading

import httpx

from omnicloud_cli.command_line import main
from omnicloud_cli.gsm_connection import GSMTransport
from omnicloud_cli.keycloak_auth import KeycloakTokens
from omnicloud_cli.public_login import GROUND, PublicLogin

dns_started = threading.Event()

def stall_dns(host, *args, **kwargs):
    if isinstance(host, bytes):
        host = host.decode("ascii")
    assert host == httpx.URL(GROUND).host, host
    dns_started.set()
    threading.Event().wait(20)
    raise socket.gaierror(socket.EAI_AGAIN, "fixture DNS lookup")

async def authenticate(self):
    self.tokens = KeycloakTokens("fixture-access", "fixture-refresh")
    return self.tokens

kind, phase, command_outcome, mode = sys.argv[1:5]
del sys.argv[1:5]
id_field = "buildId" if kind == "build" else "runId"
initialize = GSMTransport.__init__

def mock_command_transport(self, *args, **kwargs):
    initialize(self, *args, **kwargs)
    checked_contact = False

    async def get_contact(url, **kwargs):
        nonlocal checked_contact
        assert url == GROUND + "/gsm/status"
        checked_contact = True
        return httpx.Response(200, json={"connection": "connected"})

    async def send(request):
        assert request.method == "GET" and request.url.path.endswith("/fixture-id")
        assert request.headers["X-GSM-Mode"] == mode
        assert checked_contact == (mode == "real")
        # Let the production background poll reach the stalled DNS when present.
        deadline = asyncio.get_running_loop().time() + 2.5
        while not dns_started.is_set() and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.01)
        if command_outcome == "interrupted":
            signal.raise_signal(signal.SIGINT)
            await asyncio.sleep(0)
        if command_outcome == "error":
            return httpx.Response(503, json={"detail": "status unavailable"})
        return httpx.Response(200, json={id_field: "fixture-id", "phase": phase})

    self.status_client.get = get_contact
    self.transport.handle_async_request = send

GSMTransport.__init__ = mock_command_transport
PublicLogin.authenticate = authenticate
socket.getaddrinfo = stall_dns
main()
"""


@pytest.mark.parametrize(
    "kind, phase, outcome, mode",
    [
        ("build", "Pending", "success", "dev"),
        ("run", "Running", "success", "dev"),
        ("run", "Running", "error", "dev"),
        ("build", "Pending", "interrupted", "dev"),
        ("run", "Running", "success", "real"),
    ],
)
def test_one_shot_status_exits_with_slow_background_dns(
    tmp_path, kind, phase, outcome, mode
):
    env = dict(os.environ, PYTHONPATH=str(SOURCE), XDG_CONFIG_HOME=str(tmp_path))
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                CLI_WITH_STALLED_STATUS_DNS,
                kind,
                phase,
                outcome,
                mode,
                "--mode",
                mode,
                "--json",
                kind,
                "get",
                "fixture-id",
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=7,
        )
    except subprocess.TimeoutExpired as error:
        pytest.fail(
            f"CLI did not exit. stdout before timeout: {error.stdout!r}", pytrace=False
        )

    if outcome == "error":
        assert result.returncode == 1
        assert not result.stdout
        assert "503" in result.stderr
    elif outcome == "interrupted":
        assert result.returncode == 130
        assert not result.stdout
    else:
        assert result.returncode == 0, result.stderr
        id_field = "buildId" if kind == "build" else "runId"
        assert json.loads(result.stdout) == {id_field: "fixture-id", "phase": phase}
