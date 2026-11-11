import asyncio
import time
from types import SimpleNamespace

import httpx
import pytest
from prompt_toolkit.formatted_text import fragment_list_to_text

from omnicloud_cli.pass_predictions import PassPredictions


def queue():
    return SimpleNamespace(
        clients=[SimpleNamespace(access_token="onboard-token")],
        authentication="authenticated",
        status=SimpleNamespace(
            url="https://ground.test", mode="realistic", connection="connected"
        ),
        active=None,
        pending=[],
        invalidate=lambda: None,
    )


def forecast():
    window = {
        "station": "Lausanne",
        "start": "2026-11-11T14:32:00Z",
        "end": "2026-11-11T14:39:00Z",
    }
    return {
        "status": "current",
        "simulation_time": "2026-11-11T14:00:00Z",
        "horizon_end": "2026-11-12T14:00:00Z",
        "bands": {"sband": window, "xband": window},
    }


async def test_refresh_idle_cached_read_active_and_mode_identity():
    q = queue()
    predictions = PassPredictions(q)
    calls = []

    def upstream(request):
        calls.append(request)
        assert request.headers["authorization"] == "Bearer onboard-token"
        return httpx.Response(200, json=forecast())

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as http:
        await predictions.poll(http)
        assert calls[-1].method == "POST"
        q.active = object()
        predictions.last_refresh = float("-inf")
        await predictions.poll(http)
        assert calls[-1].method == "GET"
        q.active = None
        q.pending = [object()]
        await predictions.poll(http)
        assert calls[-1].method == "GET"
        q.pending = []
        q.status.connection = "disconnected"
        await predictions.poll(http)
        assert calls[-1].method == "GET"
        q.status.mode = "dev"
        await predictions.poll(http)
        assert calls[-1].method == "POST"
        assert calls[-1].headers["x-gsm-mode"] == "dev"


@pytest.mark.parametrize("status", [401, 403, 404, 503])
async def test_missing_support_or_authorization_clears_estimates(status):
    p = PassPredictions(queue())
    p.value = forecast()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(status))
    ) as http:
        await p.poll(http)
    assert p.value is None
    assert p.unsupported == (status == 404)


async def test_customer_command_cancels_optional_request_and_logout_clears():
    q = queue()
    p = PassPredictions(q)
    p.value = forecast()
    entered = asyncio.Event()

    async def slow():
        entered.set()
        await asyncio.Event().wait()

    p.task = asyncio.create_task(slow())
    await entered.wait()
    q.active = object()
    p.changed()
    with pytest.raises(asyncio.CancelledError):
        await p.task
    assert p.value is not None
    q.clients = None
    p.changed()
    assert p.value is None


def test_simulation_time_compact_width_and_expiry():
    p = PassPredictions(queue())
    p.value, p.received = forecast(), time.monotonic()
    wide = fragment_list_to_text(p.fragments(160))
    assert "Lausanne" in wide and "sim UTC" in wide
    compact = fragment_list_to_text(p.fragments(80))
    assert "S-band: 14:32" in compact and "X-band: 14:32" in compact
    assert len(compact.strip()) <= 80
    assert p.fragments(25) == []
    p.value["simulation_time"] = "2026-11-11T14:34:00Z"
    assert "now" in fragment_list_to_text(p.fragments(80))
    p.received -= 6
    assert "unavailable" in fragment_list_to_text(p.fragments(80))
