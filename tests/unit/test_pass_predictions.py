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
            url="https://ground.test", mode="real", connection="connected"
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
        predictions.next_refresh = float("-inf")
        await predictions.poll(http)
        assert calls[-1].method == "POST"
        q.active = None
        q.pending = [object()]
        await predictions.poll(http)
        assert calls[-1].method == "GET"
        q.pending = []
        q.status.connection = "disconnected"
        predictions.next_refresh = float("-inf")
        await predictions.poll(http)
        assert calls[-1].method == "POST"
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


async def test_forecast_poll_recovers_after_service_unavailable():
    p = PassPredictions(queue())
    replies = iter([httpx.Response(503), httpx.Response(200, json=forecast())])
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: next(replies))
    ) as http:
        await p.poll(http)
        assert p.value is None
        assert p.unavailable_reason == "forecast service unavailable"
        await p.poll(http)
    assert p.value == forecast()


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
    assert not p.task.done()
    assert p.value is not None
    q.clients = None
    p.changed()
    with pytest.raises(asyncio.CancelledError):
        await p.task
    assert p.value is None


def test_simulation_time_compact_width_and_expiry():
    p = PassPredictions(queue())
    p.value, p.received = forecast(), time.monotonic()
    wide = fragment_list_to_text(p.fragments(160))
    assert "Lausanne" in wide and "UTC" in wide
    compact = fragment_list_to_text(p.fragments(80))
    assert "SBand ○ 11-11 14:32 -> 14:39 UTC" in compact
    assert "XBand ○" in compact
    assert all(len(line) <= 80 for line in compact.splitlines())
    assert "SBand" in fragment_list_to_text(p.fragments(25))
    p.value["simulation_time"] = "2026-11-11T14:34:00Z"
    assert "SBand ● 11-11 14:32" in fragment_list_to_text(p.fragments(80))
    p.received -= 6
    assert "estimate unavailable" not in fragment_list_to_text(p.fragments(80))
    assert p.fragments(80).count(("ansiyellow", "◌")) == 2


@pytest.mark.parametrize(
    "current,indicator,color",
    [
        ("14:31", "○", "ansired"),
        ("14:32", "●", "ansigreen"),
        ("14:39", "○", "ansired"),
    ],
)
def test_band_window_boundaries_and_independent_states(current, indicator, color):
    p = PassPredictions(queue())
    p.value, p.received = forecast(), time.monotonic()
    p.value["simulation_time"] = f"2026-11-11T{current}:00Z"
    p.value["bands"]["xband"] = None
    fragments = p.fragments(100)
    assert (color, indicator) in fragments
    assert "XBand ○ none in forecast" in fragment_list_to_text(fragments)


def test_midnight_station_sanitization_and_stale_icon():
    p = PassPredictions(queue())
    p.value, p.received = forecast(), time.monotonic()
    window = p.value["bands"]["sband"]
    window.update(
        start="2026-11-11T23:58:00Z", end="2026-11-12T00:05:00Z", station="Lisbon\n\r"
    )
    text = fragment_list_to_text(p.fragments(100))
    assert "11-11 23:58 -> 00:05 (+1d) UTC · Lisbon" in text
    assert len(text.splitlines()) == 3
    assert "Lisbon" not in fragment_list_to_text(p.fragments(36))
    p.received -= 6
    assert p.fragments(100).count(("ansiyellow", "◌")) == 2


def test_rows_visible_before_login_and_with_unsupported_forecasts():
    p = PassPredictions(queue())
    p.queue.clients = None
    for unsupported in (False, True):
        p.unsupported = unsupported
        text = fragment_list_to_text(p.fragments(80, indent=12))
        assert text.splitlines()[1] == "            SBand ◌ forecast unavailable"
        assert text.splitlines()[2] == "            XBand ◌ forecast unavailable"


async def test_expired_forecast_token_uses_existing_refresh_and_retries_once():
    q = queue()
    calls = []
    refreshed = []

    async def refresh():
        refreshed.append(True)
        q.clients[0].access_token = "fresh-token"
        return "fresh-token"

    q.clients[0]._refresh_access_token = refresh
    p = PassPredictions(q)

    def upstream(request):
        calls.append(request.headers["authorization"])
        return (
            httpx.Response(200, json=forecast())
            if calls[-1] == "Bearer fresh-token"
            else httpx.Response(401)
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as http:
        await p.poll(http)
    assert p.value == forecast()
    assert calls == ["Bearer onboard-token", "Bearer fresh-token"]
    assert len(refreshed) == 1


async def test_forecast_auth_failure_explains_missing_pass():
    p = PassPredictions(queue())
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(401))
    ) as http:
        await p.poll(http)
    assert "sign-in expired" in fragment_list_to_text(p.band_fragments("sband", 100))


@pytest.mark.parametrize("recover_from_cache", [False, True])
async def test_real_pending_refresh_recovers_without_contact(
    monkeypatch, recover_from_cache
):
    clock = SimpleNamespace(now=100)
    monkeypatch.setattr(
        "omnicloud_cli.pass_predictions.time",
        SimpleNamespace(monotonic=lambda: clock.now),
    )
    q = queue()
    q.status.connection = "disconnected"
    p = PassPredictions(q)
    calls = []
    current = forecast()
    current["bands"]["xband"] = None

    def upstream(request):
        calls.append(request.method)
        assert request.headers["x-gsm-mode"] == "real"
        if clock.now >= (101 if recover_from_cache else 102):
            return httpx.Response(200, json=current)
        return httpx.Response(
            200, json={"status": "unavailable", "reason": "refresh_pending"}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as http:
        await p.poll(http)
        assert p.unavailable_reason == "forecast updating"
        clock.now += 1
        await p.poll(http)
        if not recover_from_cache:
            clock.now += 1
            await p.poll(http)
        assert calls == (
            ["POST", "GET"] if recover_from_cache else ["POST", "GET", "POST"]
        )
        assert "Lausanne" in fragment_list_to_text(p.band_fragments("sband", 100))
        assert "none in forecast" in fragment_list_to_text(
            p.band_fragments("xband", 100)
        )
        clock.now += 59
        await p.poll(http)
        assert calls[-1] == "GET"
        clock.now += 1
        await p.poll(http)
        assert calls[-1] == "POST"


async def test_transient_refresh_backoff_is_capped(monkeypatch):
    clock = SimpleNamespace(now=100)
    monkeypatch.setattr(
        "omnicloud_cli.pass_predictions.time",
        SimpleNamespace(monotonic=lambda: clock.now),
    )
    p = PassPredictions(queue())
    calls = []

    def upstream(request):
        calls.append(request.method)
        return httpx.Response(503)

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as http:
        for delay in (2, 4, 8, 15, 15):
            await p.poll(http)
            due = clock.now + delay
            clock.now = due - 1
            await p.poll(http)
            clock.now = due
    assert calls == ["POST", "GET"] * 5
