import asyncio
from types import SimpleNamespace

import httpx
import pytest
from prompt_toolkit.formatted_text import fragment_list_to_text

from omnicloud_cli.customer_controller import CustomerControllerClient
from omnicloud_cli.status_display import transfer_fragments
from omnicloud_cli.transfer_progress import TransferProgress
from omnicloud_cli.upload_gate import UploadGate


def status(phase="ready"):
    return {
        "id": "ticket",
        "receipt": "secret",
        "phase": phase,
        "earned_bytes": 3,
        "total_bytes": 3,
        "queue_position": 1,
        "heartbeat_seconds": 0.01,
    }


async def test_receipt_heartbeat_during_onboard_refresh_and_streamed_send(tmp_path):
    heartbeat = asyncio.Event()
    events, calls, sent = [], [], []
    source = tmp_path / "file"
    source.write_bytes(b"abc")

    async def refresh():
        await asyncio.wait_for(heartbeat.wait(), 1)
        return "fresh-onboard-token"

    async def handler(request):
        calls.append(request)
        if request.url.path.endswith("/uplink"):
            assert request.headers["authorization"] == "Bearer old"
            assert request.headers["x-gsm-transfer"] == "station"
            return httpx.Response(200, json=status())
        assert request.headers["x-transfer-receipt"] == "secret"
        if request.url.path.endswith("/keepalive"):
            assert "authorization" not in request.headers
            heartbeat.set()
        if request.method == "PUT":
            assert request.headers["authorization"] == "Bearer fresh-onboard-token"
            assert sent == [True]
            assert await request.aread() == b"abc"
        return httpx.Response(200, json=status())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = CustomerControllerClient(
            http,
            access_token="old",
            refresh_access_token=refresh,
            downlink_base_url="https://ground/downlink",
        )
        gate = UploadGate(http, "https://ground", client)
        gate.before_send = lambda: sent.append(True)
        client._transfer_gate = gate
        result = await client.uplink_file(
            "pvc", source, "file", transfer_progress=events.append
        )
    assert result["bytes"] == 3
    assert events[-1].phase == "complete"
    assert calls[-1].method == "DELETE"
    assert any(e.phase == "authenticating" for e in events)


@pytest.mark.parametrize("failure", [403, 502, "disconnect"])
async def test_final_upload_is_never_replayed(tmp_path, failure):
    puts, events, methods = [], [], []
    source = tmp_path / "file"
    source.write_bytes(b"abc")

    def handler(request):
        methods.append(request.method)
        if request.method == "PUT":
            puts.append(request)
            if failure == "disconnect":
                raise httpx.ReadError("lost reply")
            return httpx.Response(failure, json={"detail": "rejected"})
        return httpx.Response(200, json=status())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = CustomerControllerClient(
            http, access_token="old", downlink_base_url="https://ground/downlink"
        )
        client._transfer_gate = UploadGate(http, "https://ground", client)
        with pytest.raises(
            RuntimeError,
            match="Upload rejected" if failure == 403 else "Outcome unknown",
        ):
            await client.uplink_file(
                "pvc", source, "file", transfer_progress=events.append
            )
    assert len(puts) == 1 and methods[-1] == "DELETE"
    assert not any(e.phase == "complete" for e in events)


async def test_local_cancel_withdraws_waiting_ticket():
    submitted = asyncio.Event()
    methods = []

    def handler(request):
        methods.append(request.method)
        submitted.set()
        return httpx.Response(200, json=status("queued"))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        gate = UploadGate(http, "https://ground", SimpleNamespace(access_token="token"))
        task = asyncio.create_task(gate.upload("pvc", "file", 3, None, None))
        await submitted.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert methods == ["POST", "DELETE"]


def test_simulated_progress_does_not_claim_delivery():
    text = fragment_list_to_text(
        transfer_fragments(TransferProgress("uplink", 500, 500, "simulating"), 100)
    )
    assert "sim 100%" in text and "complete" not in text
    queued = fragment_list_to_text(
        transfer_fragments(TransferProgress("uplink", 0, 500, "queued", 3), 100)
    )
    assert "queue #3" in queued
    for width in (10, 20, 80):
        text = fragment_list_to_text(
            transfer_fragments(
                TransferProgress("uplink", 0, 500, "waiting_channel"), width
            )
        )
        assert "100%" not in text


async def test_expired_submission_token_refreshes_before_acceptance(tmp_path):
    source = tmp_path / "file"
    source.write_bytes(b"abc")
    accepted, refreshes = [], []

    async def refresh():
        refreshes.append(True)
        return "fresh"

    def handler(request):
        if request.url.path.endswith("/uplink"):
            if request.headers["authorization"] == "Bearer expired":
                return httpx.Response(401)
            accepted.append(request)
        return httpx.Response(200, json=status())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = CustomerControllerClient(
            http,
            access_token="expired",
            refresh_access_token=refresh,
            downlink_base_url="https://ground/downlink",
        )
        client._transfer_gate = UploadGate(http, "https://ground", client)
        await client.uplink_file("pvc", source, "file")
    assert len(accepted) == 1
    assert len(refreshes) == 2  # Before acceptance and before the final PUT.


async def test_older_endpoint_does_not_fall_back_to_raw_upload(tmp_path):
    source = tmp_path / "file"
    source.write_bytes(b"abc")
    methods = []

    def handler(request):
        methods.append(request.method)
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = CustomerControllerClient(
            http, access_token="old", downlink_base_url="https://ground/downlink"
        )
        client._transfer_gate = UploadGate(http, "https://ground", client)
        with pytest.raises(RuntimeError, match="upgrade"):
            await client.uplink_file("pvc", source, "file")
    assert methods == ["POST"]


@pytest.mark.parametrize("expired_request", ["poll", "heartbeat"])
async def test_waiting_ticket_refresh_preserves_receipt(expired_request):
    refreshed = []
    accepted = []

    async def refresh():
        refreshed.append(True)
        return "fresh"

    def handler(request):
        path = request.url.path
        if path.endswith("/uplink"):
            accepted.append(path)
            return httpx.Response(200, json=status("waiting_channel"))
        assert request.headers["X-Transfer-Receipt"] == "secret"
        kind = "heartbeat" if path.endswith("/keepalive") else "poll"
        if request.method != "DELETE" and kind == expired_request:
            if request.headers["Authorization"] == "Bearer expired":
                return httpx.Response(401)
        return httpx.Response(200, json=status())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = CustomerControllerClient(
            http, access_token="expired", refresh_access_token=refresh
        )

        async def apply_ground_identity(request):
            request.headers["Authorization"] = f"Bearer {client.access_token}"

        http.event_hooks["request"].append(apply_ground_identity)
        gate = UploadGate(http, "https://ground", client)
        async with gate.ticket("uplink", {"size": 3}, lambda _: None) as (
            url,
            _,
            ready,
        ):
            assert url.endswith("/ticket")
            assert ready["queue_position"] == 1
    assert len(accepted) == len(refreshed) == 1


@pytest.mark.parametrize("lost", [False, True])
async def test_station_staging_is_not_delivery(tmp_path, lost):
    source = tmp_path / "file"
    source.write_bytes(b"abc")
    requests = []

    def handler(request):
        requests.append(request.method)
        assert request.headers["authorization"] == "Bearer valid"
        if request.method == "PUT":
            assert request.content == b"abc"
            return httpx.Response(202)
        if request.method == "GET" and lost:
            return httpx.Response(404)
        phase = "completed" if "PUT" in requests else "staging"
        return httpx.Response(200, json=dict(status(phase), transport="station"))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = CustomerControllerClient(
            http, access_token="valid", downlink_base_url="https://ground/downlink"
        )
        client._transfer_gate = UploadGate(http, "https://ground", client)
        if lost:
            with pytest.raises(RuntimeError, match="Inspect before"):
                await client.uplink_file("pvc", source, "file")
        else:
            assert (await client.uplink_file("pvc", source, "file"))["bytes"] == 3
    assert requests == ["POST", "PUT", "GET", "DELETE"]
