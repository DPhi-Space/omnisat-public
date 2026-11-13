import asyncio
import base64
import io
import json
from types import SimpleNamespace

import httpx
import pytest
from rich.console import Console

from omnicloud_cli import command_line as cli
from omnicloud_cli.command_queue import capture_inputs
from omnicloud_cli.orbit import (
    OrbitalUnavailable,
    OrbitClient,
    orbital_view,
    validate_snapshot,
)


def token(tenant="team-a"):
    claims = (
        base64.urlsafe_b64encode(json.dumps({"tenant_id": tenant}).encode())
        .decode()
        .rstrip("=")
    )
    return f"header.{claims}.signature"


def snapshot(status="current"):
    return dict(
        status=status,
        age_seconds=0,
        observation=dict(
            run_id="run-1",
            simulation_time="2026-11-09T12:00:00Z",
            frame="TEME",
            position_km=dict(x=1, y=2, z=3),
            velocity_km_s=dict(x=4, y=5, z=6),
            latitude_deg=46,
            longitude_deg=6,
            altitude_km=550,
        ),
    )


@pytest.mark.asyncio
async def test_login_snapshot_refresh_use_ground_paths_only():
    seen = []

    async def upstream(request):
        seen.append(request)
        if request.url.path == "/gsm/auth/token":
            return httpx.Response(
                200, json=dict(access_token=token(), refresh_token="refresh")
            )
        if len(seen) == 2:
            return httpx.Response(401)
        return httpx.Response(200, json=snapshot())

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as http:
        client = OrbitClient(http, "https://gsm.test", "team-a")
        await client.login("alice", "secret")
        assert await client.snapshot() == snapshot()
    assert [r.url.path for r in seen] == [
        "/gsm/auth/token",
        "/gsm/telemetry/orbit",
        "/gsm/auth/token",
        "/gsm/telemetry/orbit",
    ]
    assert b"grant_type=refresh_token" in seen[2].content
    assert seen[3].headers["Authorization"] == "Bearer " + token()


@pytest.mark.asyncio
async def test_wrong_tenant_never_reads_orbit():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(
                200, json=dict(access_token=token("other"), refresh_token="r")
            )
        )
    ) as http:
        with pytest.raises(ValueError, match="expected tenant"):
            await OrbitClient(http, "https://gsm.test", "team-a").login("a", "b")


@pytest.mark.parametrize("code", [404, 405, 503])
@pytest.mark.asyncio
async def test_unsupported_ground_login(code):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(code))
    ) as http:
        with pytest.raises(OrbitalUnavailable):
            await OrbitClient(http, "https://gsm.test", "team-a").login("a", "b")


@pytest.mark.parametrize(
    "value",
    [
        dict(status="current"),
        dict(status="bad"),
        dict(status="unavailable", observation={}),
        {**snapshot(), "age_seconds": float("nan")},
    ],
)
def test_invalid_observation(value):
    with pytest.raises((ValueError, KeyError, TypeError)):
        validate_snapshot(value)


@pytest.mark.asyncio
async def test_watch_json_stale_and_recovery(monkeypatch, capsys):
    calls = 0

    async def read():
        nonlocal calls
        calls += 1
        if calls == 2:
            raise httpx.ConnectError("private-network-details")
        return snapshot()

    async def sleep(_):
        if calls == 3:
            raise asyncio.CancelledError

    monkeypatch.setattr("omnicloud_cli.orbit.asyncio.sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        await orbital_view(
            SimpleNamespace(snapshot=read), watch=True, as_json=True, console=Console()
        )
    output = capsys.readouterr().out
    records = [json.loads(line) for line in output.splitlines()]
    assert [r["status"] for r in records] == ["current", "stale", "current"]
    assert records[1]["observation"] == records[0]["observation"]
    assert "private-network-details" not in output


@pytest.mark.asyncio
async def test_snapshot_failure_is_error_and_unavailable_has_no_coordinates():
    async def failed():
        raise httpx.ConnectError("offline")

    with pytest.raises(httpx.ConnectError):
        await orbital_view(
            SimpleNamespace(snapshot=failed),
            watch=False,
            as_json=False,
            console=Console(),
        )

    async def unavailable():
        return dict(status="unavailable", observation=None, age_seconds=None)

    output = io.StringIO()
    await orbital_view(
        SimpleNamespace(snapshot=unavailable),
        watch=False,
        as_json=False,
        console=Console(file=output),
    )
    assert "UNAVAILABLE" in output.getvalue()
    assert "Latitude" not in output.getvalue()


def test_command_parser_and_queue_boundary():
    args = cli._command_parser().parse_args(["telemetry", "orbit", "--watch", "--json"])
    assert args.watch and args.json
    with pytest.raises(ValueError, match="foreground read"):
        capture_inputs(args)
    args = cli._parser().parse_args(["alice", "team-a", "--json", "telemetry", "orbit"])
    assert args.json
    assert "telemetry" in cli._COMMANDS


@pytest.mark.asyncio
async def test_direct_command_does_not_create_onboard_session(monkeypatch):
    called = []

    async def run(options, command):
        called.append(command)
        return 0

    monkeypatch.setattr(cli, "_run_orbit", run)
    args = cli._parser().parse_args(["alice", "team-a", "telemetry", "orbit"])
    assert await cli._run(args) == 0
    assert called == [args]


@pytest.mark.asyncio
async def test_watch_sigint_returns_success_and_restores_handler(monkeypatch):
    import signal

    from omnicloud_cli import orbit

    async def login(*args):
        return None

    async def view(*args, **kwargs):
        signal.getsignal(signal.SIGINT)(signal.SIGINT, None)
        await asyncio.sleep(0)

    monkeypatch.setattr(orbit.OrbitClient, "login", login)
    monkeypatch.setattr(orbit, "orbital_view", view)
    options = SimpleNamespace(
        gsm_url="https://gsm.test",
        tenant="team-a",
        username="a",
        insecure=False,
        request_timeout=1,
    )
    previous = signal.getsignal(signal.SIGINT)
    assert (
        await cli._run_orbit(
            options, SimpleNamespace(watch=True, json=False), password="p"
        )
        == 0
    )
    assert signal.getsignal(signal.SIGINT) is previous


@pytest.mark.asyncio
@pytest.mark.parametrize("finish", ["cancel", "error"])
async def test_real_human_watch_resolves_console_and_restores_streams(
    monkeypatch, finish
):
    import sys

    from omnicloud_cli.presentation import OutputConsole, output_console

    # Live rendering is interactive; the test runner may inherit TERM=dumb.
    monkeypatch.setenv("TERM", "xterm-256color")
    output = io.StringIO()
    proxy = OutputConsole()
    proxy.default = Console(file=io.StringIO(), force_terminal=True)
    destination = Console(file=output, force_terminal=True, width=100)
    calls = 0

    async def read():
        nonlocal calls
        calls += 1
        if calls == 3:
            if finish == "cancel":
                raise asyncio.CancelledError
            raise RuntimeError("test feed failure")
        return snapshot("current" if calls == 1 else "stale")

    async def sleep(_):
        pass

    monkeypatch.setattr("omnicloud_cli.orbit.asyncio.sleep", sleep)
    stdout, stderr = sys.stdout, sys.stderr
    with output_console(destination):
        with pytest.raises(
            asyncio.CancelledError if finish == "cancel" else RuntimeError
        ):
            await orbital_view(
                SimpleNamespace(snapshot=read), watch=True, as_json=False, console=proxy
            )
    assert sys.stdout is stdout and sys.stderr is stderr
    assert calls == 3
    assert "CURRENT" in output.getvalue() and "STALE" in output.getvalue()
    assert proxy.default.file.getvalue() == ""
