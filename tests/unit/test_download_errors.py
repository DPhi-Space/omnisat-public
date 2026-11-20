"""Streamed download failures must not kill the interactive command worker."""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from omnicloud_cli import command_line as cli
from omnicloud_cli.command_queue import CommandQueue
from omnicloud_cli.customer_controller import CustomerControllerClient
from omnicloud_cli.workspace import Workspace


class Stream(httpx.AsyncByteStream):
    def __init__(self, *chunks):
        self.chunks = chunks
        self.closed = False

    async def __aiter__(self):
        for chunk in self.chunks:
            if isinstance(chunk, Exception):
                raise chunk
            yield chunk

    async def aclose(self):
        self.closed = True


@pytest.fixture
def download_client(monkeypatch):
    from omnicloud_cli.pass_predictions import PassPredictions
    from omnicloud_cli.simulation_clock import SimulationClock

    async def idle(self):
        await asyncio.Event().wait()

    monkeypatch.setattr(PassPredictions, "run", idle)
    monkeypatch.setattr(SimulationClock, "run", idle)
    streams = []
    requests = []

    def handler(request):
        requests.append(request)
        missing = request.url.path.endswith("missing.png")
        stream = Stream(b'{"detail":"File not found"}' if missing else b"image")
        streams.append(stream)
        return httpx.Response(404 if missing else 200, stream=stream)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = CustomerControllerClient(
        http, access_token="test-token", downlink_base_url="https://files.example"
    )

    @asynccontextmanager
    async def session(*args, **kwargs):
        yield client, None

    monkeypatch.setattr(cli, "_session", session)
    monkeypatch.setattr(cli, "_cached_ids", lambda *a: [])
    monkeypatch.setattr(cli, "_remember_run_ids", lambda *a, **k: None)
    monkeypatch.setattr(cli, "_remember_build_ids", lambda *a, **k: None)
    return client, http, streams, requests


async def eventually(predicate):
    async with asyncio.timeout(2):
        while not predicate():
            await asyncio.sleep(0.005)


@pytest.mark.parametrize("policy", ["fail", "continue"])
async def test_streamed_404_keeps_queue_alive(download_client, tmp_path, policy):
    _, http, streams, requests = download_client
    output = []
    queue = CommandQueue(
        SimpleNamespace(username="test", tenant="test", error_policy=policy),
        SimpleNamespace(mode="dev", connection="connected"),
        None,
        {},
        output.append,
        password="test",
    )
    queue.render = lambda record: None
    destination = tmp_path / "image.png"
    destination.write_bytes(b"original")
    parser = cli._command_parser()
    first = queue.submit(
        parser.parse_args(["s", "downlink", "default", "missing.png", str(destination)])
    )
    second = queue.submit(
        parser.parse_args(
            ["s", "downlink", "default", "present.png", str(tmp_path / "ok.png")]
        )
    )
    worker = asyncio.create_task(queue.run())
    try:
        await eventually(lambda: first.state == "failed" or worker.done())
        assert not worker.done(), repr(worker.exception())
        assert first.state == "failed"
        assert "File not found" in first.error and "404" in first.error
        assert destination.read_bytes() == b"original"
        assert not list(tmp_path.glob(".image.png.*"))
        if policy == "fail":
            assert queue.active is None
            assert queue.pause_reason == "command failed"
            assert second.state == "pending"
            queue.control(["list"])
            assert any("#1 failed" in line for line in output)
            queue.control(["resume"])
        await eventually(lambda: second.state == "completed")
        assert (tmp_path / "ok.png").read_bytes() == b"image"
        assert len(requests) == 2  # No replay of the failed download.
        assert all(stream.closed for stream in streams)
    finally:
        await queue.close(worker)
        await http.aclose()


@pytest.mark.parametrize("body", [b'{"detail":"Missing"}', b"Missing", b""])
async def test_failed_download_reads_error_and_removes_temporary_file(tmp_path, body):
    stream = Stream(body)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(404, stream=stream)
        )
    ) as http:
        client = CustomerControllerClient(
            http, access_token="test", downlink_base_url="https://files.example"
        )
        with pytest.raises(httpx.HTTPStatusError) as caught:
            await client.downlink_file("default", "missing.png", tmp_path / "out")
        assert caught.value.response.content == body
        assert "404" in cli._format_error(caught.value)
    assert stream.closed
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("closed", [False, True])
def test_error_formatter_handles_unread_response(closed):
    response = httpx.Response(
        404,
        stream=httpx.ByteStream(b"unread"),
        request=httpx.Request("GET", "https://files.example/missing"),
        headers={"x-correlation-id": "test-correlation"},
    )
    if closed:
        response.close()
    with pytest.raises(httpx.HTTPStatusError) as caught:
        response.raise_for_status()
    formatted = cli._format_error(caught.value)
    assert "404 Not Found" in formatted
    assert "Request: GET https://files.example/missing" in formatted
    assert "Correlation ID: test-correlation" in formatted


async def test_successful_download_stays_streamed_and_refreshes_once(
    tmp_path, monkeypatch
):
    count = 0
    streams = []
    chunks = [b"a" * (1024 * 1024), b"b" * (1024 * 1024)]
    from omnicloud_cli import customer_controller

    original_temporary = customer_controller.NamedTemporaryFile
    writes = []

    def temporary(*args, **kwargs):
        file = original_temporary(*args, **kwargs)
        original_write = file.write

        def write(data):
            count = original_write(data)
            writes.append(count)
            return count

        file.write = write
        return file

    monkeypatch.setattr(customer_controller, "NamedTemporaryFile", temporary)

    class FileStream(Stream):
        async def __aiter__(self):
            yield chunks[0]
            # The first chunk must reach disk before the second is requested.
            partial = next(tmp_path.glob(".out.*"))
            assert sum(writes) == len(chunks[0])
            assert max(writes) < len(chunks[0])
            assert 0 < partial.stat().st_size <= len(chunks[0])
            yield chunks[1]

    def handler(request):
        nonlocal count
        count += 1
        assert request.headers["Authorization"] == (
            "Bearer old" if count == 1 else "Bearer new"
        )
        stream = Stream(b"expired") if count == 1 else FileStream()
        streams.append(stream)
        return httpx.Response(401 if count == 1 else 200, stream=stream)

    refresh = Mock()

    async def token():
        refresh()
        return "new"

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = CustomerControllerClient(
            http,
            access_token="old",
            refresh_access_token=token,
            downlink_base_url="https://files.example",
        )
        result = await client.downlink_file("default", "image.png", tmp_path / "out")
    assert result["bytes"] == 2 * 1024 * 1024
    assert (tmp_path / "out").read_bytes() == b"".join(chunks)
    refresh.assert_called_once_with()
    assert count == 2 and all(stream.closed for stream in streams)


async def test_interrupted_download_preserves_destination(tmp_path):
    stream = Stream(b"partial", httpx.ReadError("connection lost"))
    destination = tmp_path / "image.png"
    destination.write_bytes(b"original")
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, stream=stream)
        )
    ) as http:
        client = CustomerControllerClient(
            http, access_token="test", downlink_base_url="https://files.example"
        )
        with pytest.raises(httpx.ReadError):
            await client.downlink_file("default", "image.png", destination)
    assert destination.read_bytes() == b"original"
    assert sorted(tmp_path.iterdir()) == [destination]


@pytest.mark.parametrize("layout", ["right"])
async def test_workspace_reports_download_error_and_accepts_input(
    download_client, tmp_path, monkeypatch, layout
):
    _, http, _, _ = download_client
    monkeypatch.setenv("KEYCLOAK_PASSWORD", "test")
    with create_pipe_input() as pipe:
        view = Workspace(
            SimpleNamespace(
                layout=layout, username="test", tenant="test", error_policy="fail"
            ),
            SimpleNamespace(
                mode="dev", connection="connected", invalidate=lambda: None
            ),
            None,
            {},
            input=pipe,
            output=DummyOutput(),
        )
        # Completion acceptance is covered separately; Enter submits these commands.
        view.input.buffer.completer = None
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.app and view.app.is_running)
            pipe.send_text(f"s downlink default missing.png {tmp_path / 'out'}\n")
            await eventually(
                lambda: view.queue.records and view.queue.records[0].state == "failed"
            )
            assert "File not found" in view.queue.records[0].error
            pipe.send_text("queue list\n")
            await eventually(
                lambda: any(
                    "#1 failed" in line and "downlink" in line
                    for line in view.command_lines
                )
            )
            pipe.send_text("queue resume\n")
            await eventually(lambda: view.queue.pause_reason is None)
            pipe.send_text(f"s downlink default present.png {tmp_path / 'ok'}\n")
            await eventually(
                lambda: (
                    len(view.queue.records) == 2
                    and view.queue.records[1].state == "completed"
                )
            )
            pipe.send_text("quit\n")
            await asyncio.wait_for(task, 2)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await http.aclose()


def test_one_shot_download_error_exits_cleanly(
    download_client, tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("KEYCLOAK_PASSWORD", "test")
    monkeypatch.setattr(cli, "_check_controller_dns", lambda *a: None)
    monkeypatch.setattr(cli, "_check_keycloak_dns", lambda *a: None)
    monkeypatch.setattr(
        "sys.argv",
        [
            "omnicloud-cli",
            "s",
            "downlink",
            "default",
            "missing.png",
            str(tmp_path / "out"),
        ],
    )
    with pytest.raises(SystemExit) as caught:
        cli.main()
    assert caught.value.code == 1
    error = capsys.readouterr().err
    assert "File not found" in error and "404" in error
    assert "Traceback" not in error and "ResponseNotRead" not in error
