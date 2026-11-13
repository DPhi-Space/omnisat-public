import asyncio
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest
from prompt_toolkit.formatted_text import fragment_list_to_text

from omnicloud_cli.command_queue import CommandQueue
from omnicloud_cli.simulation_clock import SimulationClock
from omnicloud_cli.transfer_progress import TransferProgress


def queue():
    return SimpleNamespace(
        clients=[SimpleNamespace(access_token="token")],
        authentication="authenticated",
        status=SimpleNamespace(url="https://ground.test"),
        invalidate=lambda: None,
    )


async def test_sample_is_not_extrapolated_and_new_run_replaces_it(monkeypatch):
    q = queue()
    clock = SimulationClock(q)
    payload = {
        "status": "current",
        "observation": {"run_id": "one", "simulation_time": "2026-05-29T11:18:42Z"},
    }

    def response(request):
        assert request.headers["authorization"] == "Bearer token"
        assert request.url.path == "/gsm/telemetry/orbit"
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as http:
        await clock.poll(http)
        assert clock.label() == "SIM 05-29 11:18 UTC"
        now = clock.received
        monkeypatch.setattr(time, "monotonic", lambda: now + 60)
        assert clock.label() == "SIM 05-29 11:18 UTC"
        monkeypatch.setattr(time, "monotonic", lambda: now + 66)
        assert clock.label() == "SIM —"
        payload["observation"].update(
            run_id="two", simulation_time="2026-05-01T01:02:03Z"
        )
        await clock.poll(http)
        assert clock.label() == "SIM 05-01 01:02 UTC"
        q.clients = None
        clock.changed()
        assert clock.label() == "SIM —"


@pytest.mark.parametrize(
    "status,payload",
    [
        (200, {"status": "stale"}),
        (200, {"status": "unavailable"}),
        (503, {}),
        (
            200,
            {
                "status": "current",
                "observation": {"run_id": "one", "simulation_time": "bad"},
            },
        ),
    ],
)
async def test_bad_response_clears_previous_sample(status, payload):
    clock = SimulationClock(queue())
    clock.sample = datetime.now(timezone.utc)
    clock.received = time.monotonic()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(status, json=payload)
        )
    ) as http:
        await clock.poll(http)
        assert clock.label() == "SIM —"


async def test_poll_immediately_then_wait_sixty_seconds_and_cleanup(monkeypatch):
    clock = SimulationClock(queue())
    calls = []

    async def poll(http):
        calls.append("poll")

    async def wait(awaitable, timeout):
        awaitable.close()
        assert calls == ["poll"]
        assert timeout == 60
        raise asyncio.CancelledError

    monkeypatch.setattr(clock, "poll", poll)
    monkeypatch.setattr(asyncio, "wait_for", wait)
    with pytest.raises(asyncio.CancelledError):
        await clock.run()
    assert clock.sample is None


def test_clock_right_alignment_transfer_and_narrow_width():
    q = CommandQueue(
        SimpleNamespace(),
        SimpleNamespace(mode="dev", connection="connected"),
        SimpleNamespace(),
        {},
        lambda message: None,
    )
    q.footer_width = lambda: 120
    q.queues[(q.status.mode, "uplink")].active = SimpleNamespace(
        id=1,
        mode="dev",
        context=None,
        transfer=TransferProgress("uplink", 50, 100, "sending"),
    )
    lines = fragment_list_to_text(q.formatted_label()).splitlines()
    assert len(lines[0]) == 120 and lines[0].endswith("SIM —") and "↑UL" in lines[2]
    q.footer_width = lambda: 42
    lines = fragment_list_to_text(q.formatted_label()).splitlines()
    assert "↑UL" in lines[2] and lines[0].endswith("SIM —")


async def test_expired_token_uses_existing_refresh_callback():
    class Client:
        _access_token = "old"

        @property
        def access_token(self):
            return self._access_token

        async def _refresh_access_token(self):
            return "refreshed"

    q = queue()
    q.clients = [Client()]
    calls = []

    def upstream(request):
        calls.append(request.headers["authorization"])
        if len(calls) == 1:
            return httpx.Response(401)
        return httpx.Response(
            200,
            json={
                "status": "current",
                "observation": {
                    "run_id": "run",
                    "simulation_time": "2026-05-29T11:18:42Z",
                },
            },
        )

    clock = SimulationClock(q)
    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as http:
        await clock.poll(http)
    assert calls == ["Bearer old", "Bearer refreshed"]
    assert clock.label() == "SIM 05-29 11:18 UTC"
