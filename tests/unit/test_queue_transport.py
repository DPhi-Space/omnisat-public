"""Queue/session/GSM behavior through a controlled HTTP peer on loopback."""

import asyncio
import base64
import json
import ssl
from types import SimpleNamespace

import pytest

from omnicloud_cli import command_line as cli
from omnicloud_cli.command_queue import CommandQueue
from omnicloud_cli.gsm_connection import GSMTransport


async def eventually(predicate):
    async with asyncio.timeout(5):
        while not predicate():
            await asyncio.sleep(0.005)


@pytest.fixture
async def peer():
    requests = []
    tasks = set()
    state = SimpleNamespace(connection="connected", handler=None)
    token = (
        "header." + base64.urlsafe_b64encode(b'{"tenant_id":"team"}').decode() + ".sig"
    )

    async def accept(reader, writer):
        task = asyncio.current_task()
        tasks.add(task)
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            lines = head.decode().split("\r\n")
            method, path, _ = lines[0].split()
            headers = dict(line.lower().split(": ", 1) for line in lines[1:] if line)
            body = await reader.readexactly(int(headers.get("content-length", "0")))
            if headers.get("transfer-encoding") == "chunked":
                chunks = []
                while True:
                    size = int((await reader.readline()).strip(), 16)
                    if not size:
                        await reader.readline()
                        break
                    chunks.append(await reader.readexactly(size))
                    await reader.readexactly(2)
                body = b"".join(chunks)
            request = SimpleNamespace(
                method=method, path=path, headers=headers, body=body
            )
            requests.append(request)
            if path == "/gsm/status":
                status, payload, extra = 200, {"connection": state.connection}, {}
            elif path == "/gsm/transfers/uplink":
                status, payload, extra = (
                    200,
                    {
                        "id": "ticket",
                        "receipt": "test-receipt",
                        "phase": "ready",
                        "earned_bytes": 7,
                        "total_bytes": 7,
                        "queue_position": None,
                    },
                    {},
                )
            elif "/keycloak/" in path:
                status, payload, extra = (
                    200,
                    {"access_token": token, "refresh_token": "refresh"},
                    {},
                )
            else:
                status, payload, extra = 200, {"items": []}, {}
            if state.handler and path != "/gsm/status":
                result = await state.handler(request)
                if result:
                    status, payload, extra = result
            data = json.dumps(payload).encode()
            response = (
                f"HTTP/1.1 {status} Response\r\nContent-Length: {len(data)}\r\n"
                "Content-Type: application/json\r\nConnection: close\r\n"
                + "".join(f"{key}: {value}\r\n" for key, value in extra.items())
                + "\r\n"
            ).encode() + data
            writer.write(response)
            await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()
            await writer.wait_closed()
            tasks.discard(task)

    server = await asyncio.start_server(accept, "127.0.0.1", 0)
    state.url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
    state.requests = requests
    try:
        yield state
    finally:
        server.close()
        await server.wait_closed()
        for task in list(tasks):
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


@pytest.fixture
async def queue_factory(peer, monkeypatch):
    monkeypatch.setenv("KEYCLOAK_PASSWORD", "secret")
    monkeypatch.setattr(cli, "_remember_run_ids", lambda *a, **k: None)
    monkeypatch.setattr(cli, "_remember_build_ids", lambda *a, **k: None)
    queues = []

    def create(mode="realistic", timeout=None):
        tls = ssl.create_default_context()
        transport = GSMTransport(peer.url, mode, timeout, tls)
        status = SimpleNamespace(mode=mode, connection=peer.connection)
        output = []
        queue = CommandQueue(
            SimpleNamespace(username="alice", tenant="team"),
            status,
            transport,
            {"gsm_url": peer.url, "command_transport": transport, "tls_context": tls},
            output.append,
        )
        queue.render = lambda record: None
        worker = asyncio.create_task(queue.run())
        queues.append((queue, worker))
        return queue, output

    yield create
    for queue, worker in queues:
        await queue.close(worker)
        await queue.transport.aclose()


def submit(queue, command="storage list"):
    return queue.submit(cli._command_parser().parse_args(command.split()))


def routed(peer):
    return [r for r in peer.requests if r.path != "/gsm/status"]


@pytest.mark.parametrize("stage", ["login", "refresh", "retry", "multi", "transfer"])
async def test_captured_mode_across_real_http_work(
    peer, queue_factory, tmp_path, stage
):
    queue, _ = queue_factory()
    entered, release = asyncio.Event(), asyncio.Event()
    rejected = False

    async def handler(request):
        nonlocal rejected
        is_token = "/keycloak/" in request.path
        refresh = is_token and b"grant_type=refresh_token" in request.body
        service = not is_token
        if stage == "transfer" and request.path.endswith("/content"):
            assert queue.transport.service_started
            assert not queue.transport.cancel_before_dispatch()
            assert request.body == b"payload"
        pause = (
            (stage == "login" and is_token)
            or (stage == "refresh" and refresh)
            or (stage == "retry" and service and not rejected)
            or (stage == "multi" and "/billing-manager/" in request.path)
            or (stage == "transfer" and service)
        )
        if stage == "refresh" and service and not rejected:
            rejected = True
            return 401, {}, {}
        if pause and not entered.is_set():
            entered.set()
            await release.wait()
            if stage == "retry":
                rejected = True
                return 503, {}, {"X-GSM-Dispatch": "not-sent"}
        if "/billing-manager/" in request.path:
            return 200, {}, {}
        return None

    peer.handler = handler
    command = "billing usage --enrollment" if stage == "multi" else "storage list"
    if stage == "transfer":
        source = tmp_path / "upload"
        source.write_bytes(b"payload")
        command = f"storage uplink pvc {source} remote"
    first = submit(queue, command)
    second = submit(queue)
    await entered.wait()
    queue.toggle_mode()
    assert "next" in queue.label() and "#1 REALISTIC" in queue.label()
    assert second.mode is None and first.mode == "realistic"
    boundary = len(routed(peer))
    release.set()
    await eventually(lambda: second.state == "completed")
    assert first.state == "completed"
    requests = routed(peer)
    # All first-command login, refresh, retry, reads, and transfers keep its mode.
    assert all(r.headers.get("x-gsm-mode") == "realistic" for r in requests[:-1]), [
        (r.path, r.headers) for r in requests
    ]
    assert requests[-1].headers["x-gsm-mode"] == "dev"
    assert boundary >= 1
    if stage == "refresh":
        assert sum("/keycloak/" in r.path for r in requests) == 2
    if stage == "retry":
        assert len(requests) == 4
    if stage == "multi":
        assert sum("/billing-manager/" in r.path for r in requests) >= 2


async def test_dev_session_switches_to_realistic_ticket_upload(
    peer, queue_factory, tmp_path
):
    queue, _ = queue_factory(mode="dev")
    initial = submit(queue)
    await eventually(lambda: initial.state == "completed")
    queue.toggle_mode()
    source = tmp_path / "source"
    source.write_bytes(b"payload")
    upload = submit(queue, f"storage uplink pvc {source} remote")
    await eventually(lambda: upload.state == "completed")
    final = [r for r in peer.requests if r.path.endswith("/content")]
    assert len(final) == 1 and final[0].body == b"payload"
    assert final[0].headers["x-gsm-mode"] == "realistic"


@pytest.mark.parametrize("pause", [False, True])
async def test_cancel_unlimited_connectivity_wait_advances_once(
    peer, queue_factory, pause
):
    peer.connection = "disconnected"
    queue, output = queue_factory()
    first, second = submit(queue), submit(queue)
    await eventually(lambda: queue.transport.waiting)
    assert queue.transport.remaining is None
    assert queue.label() == "REALISTIC | IDRS ○ | ≡ 1 | ▶ #1"
    # It remains an active, unlimited wait even when the selected mode changes.
    queue.toggle_mode()
    await asyncio.sleep(0.03)
    assert first.mode == "realistic" and not routed(peer)
    if pause:
        queue.control(["pause"])
    queue.control(["cancel", str(first.id)])
    await eventually(lambda: queue.active is not first)
    if pause:
        assert second.state == "pending"
        queue.control(["resume"])
    await eventually(lambda: second.state == "completed")
    assert first.state == "canceled"
    assert len([line for line in output if "canceled before" in line]) == 1
    assert len(routed(peer)) == 2  # Only the next command's login and service call.
    assert all(r.headers["x-gsm-mode"] == "dev" for r in routed(peer))


async def test_explicit_offline_timeout_and_default_continue(peer, queue_factory):
    peer.connection = "disconnected"
    queue, _ = queue_factory(timeout=0.03)
    first, second = submit(queue), submit(queue)
    await eventually(lambda: first.state == "failed")
    await eventually(lambda: second.state == "failed")
    queue.toggle_mode()
    third = submit(queue)
    await eventually(lambda: third.state == "completed")
    assert not queue.pause_reason
    assert all(r.headers["x-gsm-mode"] == "dev" for r in routed(peer))


@pytest.mark.parametrize("winner", ["cancel", "dispatch"])
async def test_cancel_at_send_boundary(peer, queue_factory, winner):
    queue, output = queue_factory(mode="dev")
    # Establish the real session first so this race is at service dispatch.
    warmup = submit(queue)
    await eventually(lambda: warmup.state == "completed")
    entered, release = asyncio.Event(), asyncio.Event()
    original = queue.transport.wait

    async def wait():
        await original()
        entered.set()
        await release.wait()

    queue.transport.wait = wait
    first, second = submit(queue), submit(queue)
    await entered.wait()
    before = len(routed(peer))
    if winner == "cancel":
        queue.control(["cancel", str(first.id)])
        release.set()
        await eventually(lambda: second.state == "completed")
        assert first.state == "canceled"
        assert len(routed(peer)) == before + 1
        assert sum("canceled before" in line for line in output) == 1
    else:
        service_entered, service_release = asyncio.Event(), asyncio.Event()

        async def handler(request):
            service_entered.set()
            await service_release.wait()
            return None

        peer.handler = handler
        release.set()
        await service_entered.wait()
        with pytest.raises(ValueError, match="may already have been dispatched"):
            queue.control(["cancel", str(first.id)])
        service_release.set()
        await eventually(lambda: second.state == "completed")
        assert first.state == "completed" and len(routed(peer)) == before + 2


async def test_cancel_authentication_is_local_only(peer, queue_factory):
    queue, output = queue_factory(mode="dev")
    entered, release = asyncio.Event(), asyncio.Event()

    async def handler(request):
        if "/keycloak/" in request.path and not entered.is_set():
            entered.set()
            await release.wait()
        return None

    peer.handler = handler
    first, second = submit(queue), submit(queue)
    await entered.wait()
    queue.control(["pause"])
    queue.control(["cancel", str(first.id)])
    release.set()
    await eventually(lambda: queue.active is None)
    assert first.state == "canceled" and second.state == "pending"
    assert not any("/customer-controller/" in r.path for r in routed(peer))
    assert any("token issuance is not undone" in line for line in output)
    queue.control(["resume"])
    await eventually(lambda: second.state == "completed")


async def test_refused_send_and_unknown_outcome_cannot_be_canceled_or_replayed(
    peer, queue_factory
):
    queue, _ = queue_factory()
    entered, release = asyncio.Event(), asyncio.Event()

    async def handler(request):
        if "/keycloak/" not in request.path:
            entered.set()
            await release.wait()
            return 502, {}, {"X-GSM-Dispatch": "outcome-unknown"}
        return None

    peer.handler = handler
    first, second = submit(queue), submit(queue)
    await entered.wait()
    with pytest.raises(ValueError, match="may already"):
        queue.control(["cancel", str(first.id)])
    release.set()
    await eventually(lambda: first.state == "unknown")
    assert second.state == "pending" and queue.pause_reason == "unknown outcome"
    with pytest.raises(ValueError, match="Only pending"):
        queue.control(["cancel", str(first.id)])
    peer.handler = None
    queue.control(["resume"])
    await eventually(lambda: second.state == "completed")
    assert len(routed(peer)) == 3


async def test_waiting_command_keeps_mode_until_connectivity_returns(
    peer, queue_factory
):
    peer.connection = "disconnected"
    queue, _ = queue_factory()
    first, second = submit(queue), submit(queue)
    await eventually(lambda: queue.transport.waiting)
    queue.toggle_mode()
    assert queue.label() == "DEV · direct · next | IDRS ○ | ≡ 1 | ▶ #1 REALISTIC"
    peer.connection = "connected"
    await eventually(lambda: second.state == "completed")
    assert first.mode == "realistic" and second.mode == "dev"
    assert [r.headers["x-gsm-mode"] for r in routed(peer)] == [
        "realistic",
        "realistic",
        "dev",
    ]


async def test_real_authentication_requires_credential_correction(peer, queue_factory):
    queue, _ = queue_factory(mode="dev")

    async def handler(request):
        if "/keycloak/" in request.path and b"password=secret" in request.body:
            return 400, {}, {}
        return None

    peer.handler = handler
    first, second = submit(queue), submit(queue)
    await eventually(lambda: queue.needs_credentials)
    assert first.state == second.state == "pending"
    assert not any("/customer-controller/" in r.path for r in routed(peer))
    with pytest.raises(ValueError, match="Correct credentials"):
        queue.control(["resume"])
    queue.password = "corrected"
    queue.needs_credentials = False
    queue.control(["resume"])
    await eventually(lambda: second.state == "completed")
    assert first.state == "completed" and len(routed(peer)) == 4
