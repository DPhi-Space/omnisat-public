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
from omnicloud_cli.public_login import PublicLogin


async def eventually(predicate):
    async with asyncio.timeout(5):
        while not predicate():
            await asyncio.sleep(0.005)


@pytest.fixture
async def peer(monkeypatch, tmp_path):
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
            elif "/public-oidc/" in path:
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
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(
        PublicLogin,
        "read",
        lambda self: self.path.read_text() if self.path.exists() else None,
    )
    monkeypatch.setattr(
        PublicLogin, "save", lambda self, token: self.path.write_text(token)
    )

    async def post(self, path, **fields):
        response = await self.http.post(state.url + "/public-oidc" + path, data=fields)
        if response.status_code != 400:
            response.raise_for_status()
        return response.json()

    async def device_grant(self):
        return await self.post(
            "/token", grant_type="urn:ietf:params:oauth:grant-type:device_code"
        )

    monkeypatch.setattr(PublicLogin, "post", post)
    monkeypatch.setattr(PublicLogin, "device_grant", device_grant)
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
    monkeypatch.setattr(cli, "_remember_run_ids", lambda *a, **k: None)
    monkeypatch.setattr(cli, "_remember_build_ids", lambda *a, **k: None)
    queues = []

    def create(mode="real", timeout=None):
        tls = ssl.create_default_context()
        transport = GSMTransport(peer.url, mode, timeout, tls)
        status = SimpleNamespace(mode=mode, connection=peer.connection)
        output = []
        queue = CommandQueue(
            SimpleNamespace(username=None, tenant=None),
            status,
            transport,
            {"gsm_url": peer.url, "command_transport": transport, "tls_context": tls},
            output.append,
        )
        queue.render = lambda record: None

        async def idle():
            await asyncio.Event().wait()

        queue.clock.run = idle
        queue.predictions.run = idle
        worker = asyncio.create_task(queue.run())
        queue.test_worker = worker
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


async def test_mode_clients_share_identity_and_cancel_safe_refresh(peer):
    from omnicloud_cli.gsm_connection import OperationContext

    token_calls = []
    rejected = []
    both = asyncio.Event()
    refreshing, release = asyncio.Event(), asyncio.Event()

    async def handler(request):
        if "/public-oidc/" in request.path:
            token_calls.append(request.body)
            if b"refresh_token" in request.body:
                refreshing.set()
                await release.wait()
                # Keep a valid tenant payload while changing the token generation.
                import base64

                payload = base64.urlsafe_b64encode(b'{"tenant_id":"team"}').decode()
                return (
                    200,
                    {
                        "access_token": "new." + payload + ".sig",
                        "refresh_token": "next",
                    },
                    {},
                )
        elif not request.headers.get("authorization", "").startswith("bearer new."):
            rejected.append(request)
            if len(rejected) == 2:
                both.set()
            await both.wait()
            return 401, {}, {}

    peer.handler = handler
    transport = GSMTransport(peer.url, "dev", None, ssl.create_default_context())
    options = dict(gsm_url=peer.url, command_transport=transport)
    try:
        async with cli._session(None, None, mode="dev", **options) as dev:
            async with cli._session(
                None, None, mode="real", shared_clients=dev, **options
            ) as real:

                async def read(pair, mode):
                    with transport.operation(OperationContext(mode, None)):
                        return await pair[0].list_storage_pvcs()

                first = asyncio.create_task(read(dev, "dev"))
                second = asyncio.create_task(read(real, "real"))
                try:
                    await asyncio.wait_for(refreshing.wait(), 3)
                    first.cancel()
                    await asyncio.gather(first, return_exceptions=True)
                    release.set()
                    await asyncio.wait_for(second, 3)
                    assert len(token_calls) == 2
                    assert dev[0].access_token == real[0].access_token
                    assert {r.headers["x-gsm-mode"] for r in rejected} == {
                        "dev",
                        "real",
                    }
                finally:
                    release.set()
                    first.cancel()
                    second.cancel()
                    await asyncio.gather(first, second, return_exceptions=True)
    finally:
        await transport.aclose()


@pytest.mark.parametrize("stage", ["login", "refresh", "retry", "multi", "transfer"])
async def test_captured_mode_across_real_http_work(
    peer, queue_factory, tmp_path, stage
):
    queue, _ = queue_factory()
    entered, release = asyncio.Event(), asyncio.Event()
    rejected = False

    async def handler(request):
        nonlocal rejected
        is_token = "/public-oidc/" in request.path
        refresh = is_token and b"grant_type=refresh_token" in request.body
        service = not is_token
        if stage == "transfer" and request.path.endswith("/content"):
            assert first.context.service_started
            with queue.transport.operation(first.context):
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
    boundary = len(routed(peer))
    release.set()
    assert first.mode == second.mode == "real"
    await eventually(lambda: second.state == "completed")
    await eventually(lambda: first.state == "completed")
    assert first.state == "completed"
    requests = routed(peer)
    # All first-command login, refresh, retry, reads, and transfers keep its mode.
    assert all(r.headers.get("x-gsm-mode") == "real" for r in requests[:-1]), [
        (r.path, r.headers) for r in requests
    ]
    assert requests[-1].headers["x-gsm-mode"] == "real"
    assert boundary >= 1
    if stage == "refresh":
        assert sum("/public-oidc/" in r.path for r in requests) == 2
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
    assert final[0].headers["x-gsm-mode"] == "real"


@pytest.mark.parametrize("pause", [False, True])
async def test_cancel_unlimited_connectivity_wait_advances_once(
    peer, queue_factory, pause
):
    peer.connection = "disconnected"
    queue, output = queue_factory()
    first, second = submit(queue), submit(queue)
    await eventually(lambda: first.context is not None and first.context.waiting)
    assert first.context.remaining is None
    assert "#1" in queue.label() and "waiting link" in queue.label()
    # It remains an active, unlimited wait even when the selected mode changes.
    queue.toggle_mode()
    await asyncio.sleep(0.03)
    assert first.mode == "real"
    assert all(r.path == "/public-oidc/token" for r in routed(peer))
    if pause:
        queue.control(["pause", "--mode", "real"])
    queue.control(["cancel", str(first.id)])
    peer.connection = "connected"
    await eventually(lambda: queue.active is not first)
    if pause:
        assert second.state == "pending"
        queue.control(["resume", "--mode", "real"])
    await eventually(lambda: second.state == "completed")
    assert first.state == "canceled"
    assert len([line for line in output if "canceled before" in line]) == 1
    assert len(routed(peer)) == 2  # Only the next command's login and service call.
    assert all(
        r.headers["x-gsm-mode"] == "real"
        for r in routed(peer)
        if r.path != "/public-oidc/token"
    )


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
    assert all(
        r.headers["x-gsm-mode"] == "dev"
        for r in routed(peer)
        if r.path != "/public-oidc/token"
    )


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
        if "/public-oidc/" in request.path and not entered.is_set():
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
        if "/public-oidc/" not in request.path:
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
    await eventually(lambda: first.context is not None and first.context.waiting)
    queue.toggle_mode()
    assert queue.label().splitlines()[0].startswith("DEV")
    assert "#1 commands" not in queue.label()
    assert "REAL background: 1 active, 1 pending" in queue.label()
    assert first.mode == "real"
    peer.connection = "connected"
    await eventually(lambda: second.state == "completed")
    assert first.mode == second.mode == "real"
    assert [r.headers["x-gsm-mode"] for r in routed(peer)] == [
        "real",
        "real",
        "real",
    ]


async def test_real_authentication_requires_credential_correction(peer, queue_factory):
    queue, _ = queue_factory(mode="dev")

    async def handler(request):
        if "/public-oidc/" in request.path:
            return 400, {"error": "access_denied"}, {}
        return None

    peer.handler = handler
    first, second = submit(queue), submit(queue)
    await eventually(lambda: queue.needs_credentials)
    assert first.state == second.state == "pending"
    assert not any("/customer-controller/" in r.path for r in routed(peer))
    with pytest.raises(ValueError, match="Correct credentials"):
        queue.control(["resume"])
    peer.handler = None
    queue.begin_login()
    await queue.update_credentials(None)
    queue.login_pending = False
    queue.control(["resume"])
    await eventually(lambda: second.state == "completed")
    assert first.state == "completed" and len(routed(peer)) == 4


async def test_dev_command_bypasses_real_wait_with_independent_budget(
    peer, queue_factory
):
    peer.connection = "disconnected"
    queue, _ = queue_factory(timeout=0.3)
    real = submit(queue)
    await eventually(lambda: real.context is not None and real.context.waiting)
    queue.toggle_mode()
    dev = submit(queue)
    await eventually(lambda: dev.state == "completed")
    assert real.state == "active" and real.context.waiting
    assert dev.context is not real.context
    service = [r for r in routed(peer) if "/customer-controller/" in r.path]
    assert len(service) == 1 and service[0].headers["x-gsm-mode"] == "dev"
    await eventually(lambda: real.state == "failed")
    assert dev.state == "completed"
    assert real.context.remaining <= 0
    assert dev.context.remaining == 0.3
    assert sum("/public-oidc/" in r.path for r in routed(peer)) == 1


async def test_cancel_real_wait_does_not_cancel_active_dev_command(peer, queue_factory):
    peer.connection = "disconnected"
    entered, release = asyncio.Event(), asyncio.Event()

    async def handler(request):
        if (
            "/customer-controller/" in request.path
            and request.headers.get("x-gsm-mode") == "dev"
        ):
            entered.set()
            await release.wait()
        return None

    peer.handler = handler
    queue, _ = queue_factory()
    real = submit(queue)
    await eventually(lambda: real.context is not None and real.context.waiting)
    queue.toggle_mode()
    dev = submit(queue)
    try:
        await asyncio.wait_for(entered.wait(), 3)
        queue.control(["cancel", str(real.id)])
        await eventually(lambda: queue.queues["real", "commands"].active is None)
        assert real.state == "canceled" and dev.state == "active"
        assert dev.context.service_started and not dev.context.command_canceled
        release.set()
        await eventually(lambda: dev.state == "completed")
    finally:
        release.set()


def station_ticket(phase, **updates):
    return {
        "id": "ticket",
        "receipt": "test-receipt",
        "transport": "station",
        "phase": phase,
        "earned_bytes": 0,
        "total_bytes": 3,
        "queue_position": 1,
        "heartbeat_seconds": 0.05,
        **updates,
    }


@pytest.mark.parametrize("unknown", [True, False, None])
async def test_station_import_controls_next_upload_to_same_path(
    peer, queue_factory, tmp_path, unknown
):
    puts = []
    source = tmp_path / "input"
    source.write_bytes(b"abc")

    async def handler(request):
        if request.path == "/gsm/transfers/uplink":
            return 200, station_ticket("staging"), {}
        if request.method == "PUT":
            puts.append(request.body)
            return 202, {}, {}
        if request.path == "/gsm/transfers/ticket" and request.method == "GET":
            if len(puts) == 1:
                result = station_ticket("failed", reason="Import reply lost.")
                if unknown is not None:
                    result["outcome_unknown"] = unknown
                return 200, result, {}
            return 200, station_ticket("completed"), {}
        if request.path.endswith("/keepalive"):
            return 200, station_ticket("confirming"), {}

    peer.handler = handler
    queue, _ = queue_factory()
    command = f"storage uplink pvc {source} same-path"
    first, second = submit(queue, command), submit(queue, command)
    await eventually(lambda: first.state in {"unknown", "failed"})
    if unknown is not False:
        assert first.state == "unknown" and second.state == "pending"
        assert puts == [b"abc"]
        assert queue.queues["real", "uplink"].pause_reason == "unknown outcome"
        queue.control(["resume", "uplink"])
    else:
        assert first.state == "failed"
    await eventually(lambda: second.state == "completed")
    assert puts == [b"abc", b"abc"]


@pytest.mark.parametrize(
    "outcome", ["confirmed", "unconfirmed", "legacy", "lost", "busy"]
)
async def test_station_cancel_waits_for_ground_after_heartbeat(
    peer, queue_factory, tmp_path, outcome
):
    heartbeat, deleting, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    destination = tmp_path / "saved"
    destination.write_bytes(b"original")

    async def handler(request):
        if request.path.endswith("/keepalive"):
            heartbeat.set()
        if request.method == "DELETE":
            deleting.set()
            await release.wait()
            if outcome in {"lost", "busy"}:
                return (404 if outcome == "lost" else 409), {}, {}
            value = station_ticket("canceled")
            if outcome != "legacy":
                value["outcome_unknown"] = outcome == "unconfirmed"
            return 200, value, {}
        if request.path.startswith("/gsm/transfers/"):
            return 200, station_ticket("waiting_idrs"), {}

    peer.handler = handler
    queue, output = queue_factory()
    command = f"storage downlink pvc remote {destination}"
    first, second = submit(queue, command), submit(queue, command)
    await asyncio.wait_for(heartbeat.wait(), 3)
    if outcome == "confirmed":
        queue.control(["pause", "downlink"])
    queue.control(["cancel", str(first.id)])
    await asyncio.wait_for(deleting.wait(), 3)
    assert first.state == "active"
    with pytest.raises(ValueError, match="in progress"):
        queue.control(["cancel", str(first.id)])
    release.set()
    await eventually(lambda: queue.queues["real", "downlink"].active is None)
    assert second.state == "pending"
    assert not any("canceled before service dispatch" in line for line in output)
    if outcome == "confirmed":
        assert first.state == "canceled"
        assert any("Ground confirmed cancellation" in line for line in output)
    else:
        assert first.state == "unknown" and "unconfirmed" in first.error
        assert queue.queues["real", "downlink"].pause_reason == "unknown outcome"
    assert destination.read_bytes() == b"original"
    assert not list(tmp_path.glob(".saved.*"))
    assert not any(r.path.endswith("/content") for r in peer.requests)


async def test_shutdown_stops_worker_after_uncertain_station_cancellation(
    peer, queue_factory, tmp_path
):
    heartbeat = asyncio.Event()

    async def handler(request):
        if request.path.endswith("/keepalive"):
            heartbeat.set()
        if request.method == "DELETE":
            return 200, station_ticket("canceled", outcome_unknown=True), {}
        if request.path.startswith("/gsm/transfers/"):
            return 200, station_ticket("waiting_x"), {}

    peer.handler = handler
    queue, _ = queue_factory()
    record = submit(queue, f"storage downlink pvc remote {tmp_path / 'out'}")
    await asyncio.wait_for(heartbeat.wait(), 3)
    await asyncio.wait_for(queue.close(queue.test_worker), 3)
    assert queue.test_worker.done() and record.state == "unknown"
    assert sum(r.method == "DELETE" for r in peer.requests) == 1


@pytest.mark.parametrize("outcome", ["timeout", "restart", "never_started", "denied"])
@pytest.mark.parametrize("direction", ["downlink", "uplink"])
async def test_station_poll_loss_reconciles_before_next_transfer(
    peer, queue_factory, tmp_path, monkeypatch, outcome, direction
):
    import httpx

    from omnicloud_cli.transfer_gate import TransferGate

    original = TransferGate.ticket_request
    heartbeats = 0

    async def request(self, method, url, headers):
        reply = await original(self, method, url, headers)
        if (
            url.endswith("/keepalive")
            and heartbeats == 2
            and outcome in {"timeout", "never_started"}
        ):
            raise httpx.ReadTimeout("Lost heartbeat reply")
        return reply

    monkeypatch.setattr(TransferGate, "ticket_request", request)
    submissions = []

    async def handler(request):
        if request.path == f"/gsm/transfers/{direction}":
            submissions.append(request)
            if len(submissions) == 2:
                return 403, {}, {}
            return 200, station_ticket("queued"), {}
        if request.path.endswith("/keepalive"):
            nonlocal heartbeats
            heartbeats += 1
            if heartbeats == 1:
                phase = (
                    "waiting_x"
                    if direction == "downlink" and outcome in {"timeout", "restart"}
                    else "waiting_idrs"
                )
                return 200, station_ticket(phase), {}
            if outcome == "restart":
                return 404, {}, {}
            if outcome == "denied":
                return (
                    200,
                    station_ticket("failed", reason="Refused", outcome_unknown=False),
                    {},
                )
            return 200, station_ticket("waiting_idrs"), {}
        if request.method == "DELETE":
            if outcome in {"restart", "denied"}:
                return 404, {}, {}
            return (
                200,
                station_ticket("canceled", outcome_unknown=outcome == "timeout"),
                {},
            )

    peer.handler = handler
    queue, _ = queue_factory()
    if direction == "uplink":
        source = tmp_path / "input"
        source.write_bytes(b"abc")
        command = f"storage uplink pvc {source} remote"
    else:
        command = f"storage downlink pvc remote {tmp_path / 'result'}"
    first, second = submit(queue, command), submit(queue, command)
    await eventually(lambda: first.state in {"failed", "unknown"})
    if outcome in {"timeout", "restart"}:
        assert first.state == "unknown" and second.state == "pending"
        assert queue.queues["real", direction].pause_reason == "unknown outcome"
        assert len(submissions) == 1
        queue.control(["resume", direction])
    else:
        assert first.state == "failed"
    await eventually(lambda: second.state == "failed")
    assert len(submissions) == 2
    assert not (tmp_path / "result").exists()


@pytest.mark.parametrize("failure", ["session_write", "refresh_rejected", "still_401"])
async def test_unconfirmed_import_pauses_upload_and_preserves_auth_failure(
    peer, queue_factory, tmp_path, monkeypatch, failure
):
    source = tmp_path / "input"
    source.write_bytes(b"abc")
    puts = []
    save = PublicLogin.save

    def fail_once(login, token):
        monkeypatch.setattr(PublicLogin, "save", save)
        raise OSError("session storage unavailable")

    async def handler(request):
        if request.path == "/gsm/transfers/uplink":
            return 200, station_ticket("staging", heartbeat_seconds=60), {}
        if request.method == "PUT":
            puts.append(request.body)
            return 202, {}, {}
        if request.method == "DELETE":
            return 409, {}, {}
        if request.path == "/gsm/transfers/ticket" and request.method == "GET":
            if len(puts) == 1:
                if failure == "session_write":
                    monkeypatch.setattr(PublicLogin, "save", fail_once)
                return 401, {}, {}
            return 200, station_ticket("completed"), {}
        if (
            failure == "refresh_rejected"
            and len(puts) == 1
            and "/public-oidc/" in request.path
        ):
            return 400, {"error": "invalid_grant"}, {}

    monkeypatch.setattr(
        PublicLogin, "clear", lambda self: self.path.unlink(missing_ok=True)
    )
    peer.handler = handler
    queue, _ = queue_factory()
    command = f"storage uplink pvc {source} same-path"
    first, second = submit(queue, command), submit(queue, command)
    await eventually(lambda: first.state in {"failed", "unknown"})
    assert first.state == "unknown" and second.state == "pending"
    assert puts == [b"abc"]
    assert queue.queues["real", "uplink"].pause_reason == "unknown outcome"
    if failure != "session_write":
        assert queue.needs_credentials
        assert "login" in first.error and "Inspect" in first.error
        down = f"storage downlink pvc remote {tmp_path / 'out'}"
        others = [submit(queue), submit(queue, down)]
        queue.toggle_mode()
        others.extend([submit(queue), submit(queue, down), submit(queue, command)])
        await asyncio.sleep(0)
        assert all(item.state == "pending" for item in others)
        with pytest.raises(ValueError, match="Correct credentials"):
            queue.control(["resume", "--mode", "all"])
        queue.begin_login()
        await queue.update_credentials(None)
        queue.login_pending = False
        assert queue.queues["real", "uplink"].pause_reason == "unknown outcome"
        assert second.state == "pending"
        failure = "recovered"
    queue.control(["resume", "uplink", "--mode", "real"])
    await eventually(lambda: second.state == "completed")
    assert puts == [b"abc", b"abc"]


@pytest.mark.parametrize("failure", ["staging", "keepalive", "partial_status"])
async def test_station_failure_preserves_queue_and_login_state(
    peer, queue_factory, tmp_path, failure
):
    source = tmp_path / "input"
    source.write_bytes(b"abc")
    puts = []

    async def handler(request):
        if request.path == "/gsm/transfers/uplink":
            if failure == "keepalive":
                return 200, station_ticket("queued"), {}
            return 200, station_ticket("staging", heartbeat_seconds=60), {}
        if request.method == "PUT":
            puts.append(request.body)
            return (401 if failure == "staging" else 202), {}, {}
        if request.path.endswith("/keepalive") or request.method == "DELETE":
            return 401, {}, {}
        if request.path == "/gsm/transfers/ticket":
            return 200, {"phase": "importing"}, {}

    peer.handler = handler
    queue, _ = queue_factory()
    command = f"storage uplink pvc {source} same-path"
    first, second = submit(queue, command), submit(queue, command)
    await eventually(
        lambda: first.state in {"failed", "unknown"} or queue.test_worker.done()
    )
    assert not queue.test_worker.done()
    assert first.state == ("failed" if failure == "staging" else "unknown")
    if failure != "partial_status":
        assert queue.needs_credentials
        other = submit(queue)
        await asyncio.sleep(0)
        assert other.state == "pending"
    else:
        assert queue.queues["real", "uplink"].pause_reason == "unknown outcome"
    assert second.state == "pending"
    assert puts == ([] if failure == "keepalive" else [b"abc"])
