import asyncio

import httpx
import pytest
from prompt_toolkit.formatted_text import fragment_list_to_text

from omnicloud_cli.customer_controller import CustomerControllerClient
from omnicloud_cli.status_display import transfer_fragments
from omnicloud_cli.transfer_progress import TransferProgress


class Stream(httpx.AsyncByteStream):
    def __init__(self, data, fail=False):
        self.data, self.fail = data, fail

    async def __aiter__(self):
        yield self.data
        if self.fail:
            raise httpx.ReadError("interrupted")


def client(http, refresh=None):
    return CustomerControllerClient(
        http,
        access_token="old",
        refresh_access_token=refresh,
        downlink_base_url="https://files.example",
    )


@pytest.mark.parametrize("snapshot", [True, False])
@pytest.mark.parametrize("size", [0, 40001])
async def test_upload_chunks_retry_and_confirmation(tmp_path, snapshot, size):
    data = b"a" * size
    source = tmp_path / "source"
    source.write_bytes(data)
    events, attempts = [], []

    async def handler(request):
        chunks = [chunk async for chunk in request.stream]
        attempts.append(chunks)
        assert all(len(chunk) <= 16384 for chunk in chunks)
        assert b"".join(chunks) == data
        assert events[-1].phase == "confirming"
        assert events[-1].transferred == size
        await asyncio.sleep(0)
        return httpx.Response(401 if len(attempts) == 1 else 200)

    # A transport that consumes the request itself preserves its chunk boundaries.
    class Transport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            return await handler(request)

    async def refresh():
        return "new"

    async with httpx.AsyncClient(transport=Transport()) as http:
        result = await client(http, refresh).uplink_file(
            "pvc",
            source,
            "remote",
            snapshot=data if snapshot else None,
            transfer_progress=events.append,
        )
    assert result["bytes"] == size
    assert len(attempts) == 2
    assert [e.transferred for e in events if e.phase == "sending"].count(0) >= 2
    assert events[-1].phase == "complete"


@pytest.mark.parametrize("length", [None, "40001", "invalid", "0"])
async def test_download_progress_and_atomic_completion(tmp_path, length):
    data = b"a" * (0 if length == "0" else 40001)
    destination = tmp_path / "destination"
    destination.write_bytes(b"original")
    events = []

    def update(event):
        events.append(event)
        assert destination.read_bytes() == (
            data if event.phase == "complete" else b"original"
        )

    def handler(request):
        return httpx.Response(
            200,
            headers={} if length is None else {"Content-Length": length},
            stream=Stream(data),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        await client(http).downlink_file(
            "pvc", "remote", destination, transfer_progress=update
        )
    received = [e for e in events if e.phase == "receiving"]
    assert received[-1].transferred == len(data)
    assert received[0].total == (int(length) if length and length.isdecimal() else None)
    assert all(
        b.transferred - a.transferred <= 16384 for a, b in zip(received, received[1:])
    )
    assert events[-1].phase == "complete"
    assert list(tmp_path.iterdir()) == [destination]


async def test_interrupted_download_keeps_destination(tmp_path):
    destination = tmp_path / "destination"
    destination.write_bytes(b"original")
    events = []
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, stream=Stream(b"a" * 20000, fail=True))
        )
    ) as http:
        with pytest.raises(httpx.ReadError):
            await client(http).downlink_file(
                "pvc", "remote", destination, transfer_progress=events.append
            )
    assert destination.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [destination]
    assert not any(e.phase == "complete" for e in events)


@pytest.mark.parametrize(
    "direction,color", [("uplink", "#FF9F43"), ("downlink", "#4DA3FF")]
)
def test_footer_width_color_and_animation(monkeypatch, direction, color):
    monkeypatch.delenv("NO_COLOR", raising=False)
    event = TransferProgress(direction, 25000, 40000, "receiving")
    wide = transfer_fragments(event, 60)
    narrow = transfer_fragments(event, 10)
    assert wide[0][0] == color
    assert "62%" in fragment_list_to_text(narrow)
    assert len(fragment_list_to_text(wide)) <= 60
    assert len(fragment_list_to_text(narrow)) <= 10
    assert "KiB" in fragment_list_to_text(wide)
    assert "KiB" not in fragment_list_to_text(narrow)
    waiting = TransferProgress(direction)
    assert transfer_fragments(waiting, 40, tick=0) != transfer_fragments(
        waiting, 40, tick=1
    )
    monkeypatch.setenv("NO_COLOR", "1")
    assert transfer_fragments(event, 60)[0][0] == ""


async def test_retry_and_encoded_download(tmp_path):
    import gzip

    data = b"a" * 20000
    events, requests = [], []

    def handler(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(401)
        encoded = gzip.compress(data)
        return httpx.Response(
            200,
            headers={"Content-Encoding": "gzip", "Content-Length": str(len(encoded))},
            stream=Stream(encoded),
        )

    async def refresh():
        return "new"

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        await client(http, refresh).downlink_file(
            "pvc", "remote", tmp_path / "out", transfer_progress=events.append
        )
    assert (tmp_path / "out").read_bytes() == data
    assert len([e for e in events if e.phase == "waiting"]) == 2
    assert all(e.total is None for e in events if e.phase == "receiving")
    assert requests[-1].headers["Authorization"] == "Bearer new"


async def test_cancel_download_cleans_temporary_file(tmp_path):
    entered = asyncio.Event()

    class HeldStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"a" * 16384
            entered.set()
            await asyncio.Event().wait()

    destination = tmp_path / "out"
    destination.write_bytes(b"original")
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, stream=HeldStream())
        )
    ) as http:
        task = asyncio.create_task(
            client(http).downlink_file("pvc", "remote", destination)
        )
        await asyncio.wait_for(entered.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert destination.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [destination]


async def test_queue_retains_latest_without_transcript_updates():
    from types import SimpleNamespace
    from unittest.mock import Mock

    from omnicloud_cli.command_queue import CommandQueue, QueuedCommand

    output = Mock()
    status = SimpleNamespace(mode="dev", connection="connected")
    queue = CommandQueue(SimpleNamespace(), status, None, {}, output, password="test")
    queue.queues[(queue.status.mode, "uplink")].active = QueuedCommand(1, SimpleNamespace(), state="active", queue_name="uplink")
    queue.invalidate = Mock()
    for count in range(100):
        queue.transfer_update(TransferProgress("uplink", count, 100, "sending"))
    assert queue.active.transfer.transferred == 99
    assert queue.invalidate.call_count == 1
    output.assert_not_called()
    queue.transfer_update(TransferProgress("uplink", 100, 100, "confirming"))
    assert queue.invalidate.call_count == 2
    assert "confirming" in queue.label()
    queue.progress_timer.cancel()
