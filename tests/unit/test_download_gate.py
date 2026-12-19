import asyncio
import json

import httpx
import pytest
from prompt_toolkit.formatted_text import fragment_list_to_text

from omnicloud_cli.customer_controller import CustomerControllerClient
from omnicloud_cli.status_display import transfer_fragments
from omnicloud_cli.transfer_gate import TransferGate
from omnicloud_cli.transfer_progress import TransferProgress


def status(phase="ready"):
    return dict(
        id="ticket",
        receipt="secret",
        phase=phase,
        earned_bytes=3,
        fetched_bytes=3,
        total_bytes=3,
        queue_position=1,
        heartbeat_seconds=0.01,
    )


class Stream(httpx.AsyncByteStream):
    def __init__(self, body=b"abc", failure=None, gate=None):
        self.body, self.failure, self.gate = body, failure, gate

    async def __aiter__(self):
        if self.gate is not None:
            await self.gate.wait()
        yield self.body
        if self.failure:
            raise self.failure


def controller(http, refresh=None):
    client = CustomerControllerClient(
        http,
        access_token="valid",
        refresh_access_token=refresh,
        downlink_base_url="https://ground/downlink",
    )
    client._transfer_gate = TransferGate(http, "https://ground", client)
    return client


async def test_valid_token_needs_no_refresh_and_atomically_saves(tmp_path):
    destination = tmp_path / "destination"
    destination.write_bytes(b"original")
    methods, events = [], []

    async def refresh():
        raise AssertionError("Valid-token cached delivery must not wait for GEO ISL")

    def handler(request):
        methods.append((request.method, request.url.path))
        if request.url.path.endswith("/downlink"):
            assert json.loads(request.content) == {"volume": "pvc", "path": "directory"}
        else:
            assert request.headers["x-transfer-receipt"] == "secret"
        if request.url.path.endswith("/content"):
            assert request.headers["authorization"] == "Bearer valid"
            return httpx.Response(200, stream=Stream())
        return httpx.Response(200, json=status())

    def update(event):
        events.append(event)
        assert destination.read_bytes() == (
            b"abc" if event.phase == "complete" else b"original"
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        result = await controller(http, refresh).downlink_file(
            "pvc", "directory", destination, transfer_progress=update
        )
    assert result["bytes"] == 3 and events[-1].phase == "complete"
    assert methods[-1][0] == "DELETE" and not any("/files/" in p for _, p in methods)
    assert not list(tmp_path.glob(".destination.*"))


@pytest.mark.parametrize(
    "failure", ["short", "long", "disconnect", "save", "cancel", "403"]
)
async def test_failed_or_interrupted_download_preserves_destination_without_replay(
    tmp_path, failure
):
    destination = tmp_path / "destination"
    destination.write_bytes(b"original")
    calls, events = [], []

    def handler(request):
        calls.append(request)
        if request.url.path.endswith("/content"):
            if failure == "403":
                return httpx.Response(403)
            body = (
                b"ab"
                if failure == "short"
                else b"abcd"
                if failure == "long"
                else b"abc"
            )
            return httpx.Response(
                200,
                stream=Stream(
                    body, httpx.ReadError("lost") if failure == "disconnect" else None
                ),
            )
        return httpx.Response(200, json=status())

    def update(event):
        events.append(event)
        if event.phase == "receiving" and event.transferred:
            if failure == "save":
                raise OSError("disk full")
            if failure == "cancel":
                raise asyncio.CancelledError

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(
            (RuntimeError, ValueError, httpx.HTTPError, asyncio.CancelledError)
        ):
            await controller(http).downlink_file(
                "pvc", "file", destination, transfer_progress=update
            )
    assert destination.read_bytes() == b"original"
    assert not list(tmp_path.glob(".destination.*"))
    assert len([r for r in calls if r.url.path.endswith("/content")]) == 1
    assert calls[-1].method == "DELETE" and not any(
        e.phase == "complete" for e in events
    )


async def test_heartbeat_continues_during_fetch_authentication_and_delivery(
    tmp_path, monkeypatch
):
    heartbeat = asyncio.Event()
    heartbeats, events, attempts = [], [], []
    original_sleep = asyncio.sleep

    async def fast_poll(delay):
        await original_sleep(0.02 if delay == 1 else delay)

    monkeypatch.setattr("omnicloud_cli.transfer_gate.asyncio.sleep", fast_poll)

    async def refresh():
        heartbeat.clear()
        await asyncio.wait_for(heartbeat.wait(), 1)
        return "fresh"

    def handler(request):
        if request.url.path.endswith("/downlink"):
            return httpx.Response(200, json=status("fetching"))
        if request.url.path.endswith("/keepalive"):
            heartbeats.append(True)
            heartbeat.set()
        if request.url.path.endswith("/content"):
            attempts.append(request)
            if len(attempts) == 1:
                return httpx.Response(401)
            assert request.headers["authorization"] == "Bearer fresh"
            heartbeat.clear()
            return httpx.Response(200, stream=Stream(gate=heartbeat))
        return httpx.Response(200, json=status())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        await controller(http, refresh).downlink_file(
            "pvc", "file", tmp_path / "file", transfer_progress=events.append
        )
    assert len(heartbeats) >= 3
    assert {e.phase for e in events} >= {
        "fetching",
        "authenticating",
        "receiving",
        "saving",
        "complete",
    }


@pytest.mark.parametrize(
    "phase", ["fetch_queued", "fetching", "queued", "waiting_channel", "simulating"]
)
def test_downlink_progress_fits_narrow_terminals_without_repeating_band(phase):
    for width in (1, 8, 20, 80):
        text = fragment_list_to_text(
            transfer_fragments(TransferProgress("downlink", 1, 3, phase, 2), width)
        )
        assert len(text) <= width and "S-band" not in text
    text = fragment_list_to_text(
        transfer_fragments(TransferProgress("downlink", 0, 3, "waiting_channel"), 80)
    )
    assert "waiting" in text and "X-band" not in text


async def test_same_length_station_corruption_preserves_destination(tmp_path):
    destination = tmp_path / "saved"
    destination.write_bytes(b"original")

    def handler(request):
        if request.url.path.endswith("/content"):
            return httpx.Response(200, content=b"abc")
        return httpx.Response(
            200, json=dict(status(), transport="station", sha256="0" * 64)
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(RuntimeError, match="checksum"):
            await controller(http).downlink_file("pvc", "remote", destination)
    assert destination.read_bytes() == b"original"
    assert not list(tmp_path.glob(".saved.*"))
