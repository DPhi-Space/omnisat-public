"""Queue lifecycle and terminal integration without a live GSM."""

import asyncio
from contextlib import asynccontextmanager, nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from prompt_toolkit import PromptSession
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from omnicloud_cli import command_line as cli
from omnicloud_cli import command_queue as cq
from omnicloud_cli.gsm_connection import DevModeForbiddenError
from omnicloud_cli.keycloak_auth import AuthenticationError


async def eventually(predicate):
    async with asyncio.timeout(3):
        while not predicate():
            await asyncio.sleep(0.005)


@pytest.fixture
def setup_queue(monkeypatch):
    monkeypatch.setenv("KEYCLOAK_PASSWORD", "private-password")
    status = SimpleNamespace(
        mode="real",
        connection="disconnected",
        label=lambda: "communication: disconnected",
    )
    output = []
    transport = Mock()
    transport.operation = lambda context: nullcontext()
    options = SimpleNamespace(username="alice", tenant="team", error_policy="fail")
    queue = cq.CommandQueue(options, status, transport, {}, output.append)

    async def idle():
        await asyncio.Event().wait()

    queue.clock.run = idle
    queue.predictions.run = idle
    logins = []

    @asynccontextmanager
    async def session(*args, **kwargs):
        logins.append(kwargs)
        yield object(), object()

    monkeypatch.setattr(cli, "_session", session)
    monkeypatch.setattr(cli, "_render", lambda *a, **k: None)
    monkeypatch.setattr(cli, "_remember_run_ids", lambda *a, **k: None)
    monkeypatch.setattr(cli, "_remember_build_ids", lambda *a, **k: None)
    return queue, logins, output


def submit(queue, text="storage list"):
    return queue.submit(cli._command_parser().parse_args(text.split()))


async def test_three_queues_progress_independently_and_keep_fifo(
    setup_queue, monkeypatch, tmp_path
):
    queue, _, _ = setup_queue
    queue.render = lambda record: None

    async def idle():
        await asyncio.Event().wait()

    monkeypatch.setattr(queue.clock, "run", idle)
    monkeypatch.setattr(queue.predictions, "run", idle)
    source = tmp_path / "input"
    source.write_bytes(b"data")
    release = {name: asyncio.Event() for name in ("commands", "uplink", "downlink")}
    started = []

    async def execute(client, args, **kwargs):
        name = getattr(args, "storage_command", "commands")
        name = name if name in {"uplink", "downlink"} else "commands"
        started.append(name)
        await release[name].wait()
        return {}

    monkeypatch.setattr(cli, "_execute", execute)
    command = submit(queue)
    upload = submit(queue, f"storage uplink pvc {source} remote")
    download = submit(queue, f"storage downlink pvc remote {tmp_path / 'out'}")
    next_command = submit(queue)
    worker = asyncio.create_task(queue.run())
    try:
        await eventually(lambda: len(started) == 3)
        assert set(started) == set(release)
        assert next_command.state == "pending"
        release["commands"].set()
        await eventually(lambda: next_command.state == "completed")
        assert command.state == "completed"
        assert upload.state == download.state == "active"
        release["uplink"].set()
        await eventually(lambda: upload.state == "completed")
        assert download.state == "active"
        release["downlink"].set()
        await eventually(lambda: download.state == "completed")
    finally:
        await queue.close(worker)


async def test_cancellation_isolated_between_active_queues(
    setup_queue, monkeypatch, tmp_path
):
    import ssl

    from omnicloud_cli.gsm_connection import GSMTransport

    queue, _, _ = setup_queue
    queue.status.mode = "dev"
    queue.clients = (object(), object())
    queue.mode_clients["dev"] = queue.clients
    queue.authentication = "authenticated"
    queue.render = lambda record: None
    queue.transport = GSMTransport(
        "http://gsm", "dev", None, ssl.create_default_context()
    )
    release = asyncio.Event()

    async def execute(client, args, **kwargs):
        if args.storage_command == "uplink":
            queue.transport.service_started = True
        await release.wait()
        return {}

    monkeypatch.setattr(cli, "_execute", execute)
    source = tmp_path / "input"
    source.write_bytes(b"data")
    command = submit(queue)
    upload = submit(queue, f"storage uplink pvc {source} remote")
    download = submit(queue, f"storage downlink pvc remote {tmp_path / 'out'}")
    worker = asyncio.create_task(queue.run())
    try:
        await eventually(
            lambda: (
                upload.context is not None
                and upload.context.service_started
                and download.context is not None
            )
        )
        queue.control(["cancel", str(download.id)])
        await eventually(
            lambda: queue.queues[(queue.status.mode, "downlink")].active is None
        )
        assert download.state == "canceled"
        assert upload.state == command.state == "active"
        with pytest.raises(ValueError, match="service request may already"):
            queue.control(["cancel", str(upload.id)])
        assert not upload.context.command_canceled
        release.set()
        await eventually(lambda: command.state == upload.state == "completed")
    finally:
        release.set()
        await queue.close(worker)
        await queue.transport.aclose()


def test_scoped_controls_preserve_other_pending_operations(setup_queue, tmp_path):
    queue, _, output = setup_queue
    command = submit(queue)
    download = submit(queue, f"storage downlink pvc remote {tmp_path / 'out'}")
    queue.control(["pause", "downlink"])
    assert queue.queues[(queue.status.mode, "downlink")].pause_reason == "user"
    assert queue.queues[(queue.status.mode, "commands")].pause_reason is None
    queue.control(["list", "downlink"])
    assert all("#1" not in line for line in output[2:])
    queue.control(["clear", "downlink"])
    assert download.state == "canceled" and command.state == "pending"
    queue.control(["resume", "downlink"])
    assert queue.queues[(queue.status.mode, "downlink")].pause_reason is None
    with pytest.raises(ValueError, match="target"):
        queue.control(["clear", "invalid"])
    assert command.state == "pending"


@pytest.mark.parametrize("failed_queue", ["commands", "uplink", "downlink"])
async def test_unknown_outcome_pauses_only_own_queue(
    setup_queue, monkeypatch, tmp_path, failed_queue
):
    queue, _, _ = setup_queue
    queue.render = lambda record: None
    source = tmp_path / "input"
    source.write_bytes(b"data")
    commands = {
        "commands": "storage list",
        "uplink": f"storage uplink pvc {source} remote",
        "downlink": f"storage downlink pvc remote {tmp_path / 'out'}",
    }
    failed_once = False
    calls = []

    async def execute(client, args, **kwargs):
        nonlocal failed_once
        name = getattr(args, "storage_command", "commands")
        name = name if name in {"uplink", "downlink"} else "commands"
        calls.append(name)
        if name == failed_queue and not failed_once:
            failed_once = True
            raise RuntimeError("Outcome unknown: response lost")
        return {}

    monkeypatch.setattr(cli, "_execute", execute)
    records = {name: submit(queue, command) for name, command in commands.items()}
    subsequent = submit(queue, commands[failed_queue])
    worker = asyncio.create_task(queue.run())
    try:
        await eventually(
            lambda: all(
                record.state in {"completed", "unknown"} for record in records.values()
            )
        )
        assert records[failed_queue].state == "unknown"
        assert subsequent.state == "pending"
        assert (
            queue.queues[(queue.status.mode, failed_queue)].pause_reason
            == "unknown outcome"
        )
        assert all(
            state.pause_reason is None
            for name, state in queue.queues.items()
            if name != (queue.status.mode, failed_queue)
        )
        queue.control(["resume", failed_queue])
        await eventually(lambda: subsequent.state == "completed")
        assert records[failed_queue].state == "unknown"
        assert calls.count(failed_queue) == 2
    finally:
        await queue.close(worker)


def test_submission_captures_mode_and_transfer_queue(setup_queue, tmp_path):
    queue, _, _ = setup_queue
    source = tmp_path / "input"
    source.write_bytes(b"payload")
    first = submit(queue)
    queue.toggle_mode()
    second = submit(queue, f"storage uplink pvc {source} remote")
    third = submit(queue, f"storage downlink pvc remote {tmp_path / 'output'}")
    queue.toggle_mode()
    assert [record.mode for record in (first, second, third)] == [
        "real",
        "dev",
        "dev",
    ]
    assert [record.queue_name for record in (first, second, third)] == [
        "commands",
        "uplink",
        "downlink",
    ]
    assert [record.id for record in queue.records] == [1, 2, 3]


async def test_simultaneous_progress_is_bound_to_operation(setup_queue):
    from omnicloud_cli.transfer_progress import TransferProgress

    queue, _, _ = setup_queue
    upload = cq.QueuedCommand(
        1, SimpleNamespace(), state="active", mode="dev", queue_name="uplink"
    )
    download = cq.QueuedCommand(
        2, SimpleNamespace(), state="active", mode="real", queue_name="downlink"
    )
    queue.queues[(upload.mode, "uplink")].active = upload
    queue.queues[(queue.status.mode, "downlink")].active = download
    try:
        queue.transfer_update(TransferProgress("uplink", 25, 100, "sending"), upload)
        queue.transfer_update(
            TransferProgress("downlink", 75, 100, "receiving"), download
        )
        label = queue.label()
        assert "↓DL" in label and "↑UL" not in label and "75%" in label
        assert "DEV background: 1 active" in label
        queue.toggle_mode()
        assert "↑UL" in queue.label() and "25%" in queue.label()
        upload.state = "completed"
        queue.transfer_update(TransferProgress("uplink", 90, 100, "sending"), upload)
        assert upload.transfer.transferred == 25
        assert download.transfer.transferred == 75
    finally:
        if queue.progress_timer:
            queue.progress_timer.cancel()


@pytest.mark.asyncio
async def test_paused_fifo_and_new_submissions_during_execution(
    setup_queue, monkeypatch
):
    queue, logins, output = setup_queue
    entered, finish = asyncio.Event(), asyncio.Event()
    calls = []

    async def execute(client, args, **kwargs):
        calls.append(args)
        if len(calls) == 1:
            entered.set()
            await finish.wait()
        return {"items": []}

    monkeypatch.setattr(cli, "_execute", execute)
    first, second = submit(queue), submit(queue)
    queue.control(["pause"])
    worker = asyncio.create_task(queue.run())
    try:
        await asyncio.sleep(0.03)
        assert logins == [] and not calls
        assert queue.transport.begin_command.call_count == 0
        queue.control(["list"])
        queue.status.connection = "connected"
        queue.control(["resume"])
        await asyncio.wait_for(entered.wait(), 2)
        third = submit(queue)
        assert [r.id for r in queue.pending] == [second.id, third.id]
        assert queue.active is first
        finish.set()
        await eventually(lambda: third.state == "completed")
        assert calls == [first.args, second.args, third.args]
        assert len(logins) == 1
        assert all(record.context is not None for record in queue.records)
        assert "private-password" not in str(output) + repr(queue.records)
    finally:
        await queue.close(worker)


@pytest.mark.asyncio
async def test_pause_cancel_clear_and_shutdown_active(setup_queue, monkeypatch):
    queue, _, output = setup_queue
    entered, finish = asyncio.Event(), asyncio.Event()

    async def execute(*args, **kwargs):
        entered.set()
        await finish.wait()
        return []

    monkeypatch.setattr(cli, "_execute", execute)
    queue.status.mode = "dev"
    first, second, third = submit(queue), submit(queue), submit(queue)
    worker = asyncio.create_task(queue.run())
    try:
        await entered.wait()
        queue.control(["pause"])
        queue.transport.cancel_before_dispatch.return_value = False
        with pytest.raises(ValueError, match="service request may already"):
            queue.control(["cancel", str(first.id)])
        queue.control(["cancel", str(second.id)])
        finish.set()
        await eventually(lambda: first.state == "completed")
        assert third.state == "pending" and second.state == "canceled"
        queue.control(["clear"])
        assert third.state == "canceled"
        fourth = submit(queue)
        entered.clear()
        finish.clear()
        queue.control(["resume"])
        await entered.wait()
        fifth = submit(queue)
        fourth.context.service_started = True
        await queue.close(worker)
        assert fourth.state == "unknown" and fifth.state == "canceled"
        assert any("inspect remote work" in item for item in output)
    finally:
        await queue.close(worker)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "policy,unknown",
    [
        ("fail", False),
        ("continue", False),
        ("fail", True),
        ("continue", True),
        (None, False),
        (None, True),
    ],
)
async def test_error_policy_and_no_replay(setup_queue, monkeypatch, policy, unknown):
    queue, _, _ = setup_queue
    queue.status.mode = "dev"
    if policy is None:
        del queue.options.error_policy
    else:
        queue.options.error_policy = policy
    calls = []

    async def execute(client, args, **kwargs):
        calls.append(args)
        if len(calls) == 1:
            raise RuntimeError(
                "Outcome unknown: response lost" if unknown else "ordinary failure"
            )
        return []

    monkeypatch.setattr(cli, "_execute", execute)
    first, second = submit(queue), submit(queue)
    worker = asyncio.create_task(queue.run())
    try:
        await eventually(lambda: first.error)
        if policy == "fail" or unknown:
            assert second.state == "pending" and queue.pause_reason
            queue.control(["resume"])
        await eventually(lambda: second.state == "completed")
        assert calls == [first.args, second.args]
        assert first.state == ("unknown" if unknown else "failed")
    finally:
        await queue.close(worker)


@pytest.mark.asyncio
async def test_auth_failure_requires_explicit_correction(setup_queue, monkeypatch):
    queue, _, output = setup_queue
    queue.status.mode = "dev"
    logins = []
    calls = []

    @asynccontextmanager
    async def session(*args, **kwargs):
        logins.append(kwargs["password"])
        if len(logins) == 1:
            raise AuthenticationError("private-password should never be displayed")
        yield object(), object()

    async def execute(*args, **kwargs):
        calls.append(args)
        return []

    monkeypatch.setattr(cli, "_session", session)
    monkeypatch.setattr(cli, "_execute", execute)
    first = submit(queue)
    worker = asyncio.create_task(queue.run())
    try:
        await eventually(lambda: queue.needs_credentials)
        assert first.state == "pending" and not calls
        with pytest.raises(ValueError, match="Correct credentials"):
            queue.control(["resume"])
        assert "private-password" not in str(output)
        queue.password = "corrected"
        queue.needs_credentials = False
        queue.control(["resume"])
        await eventually(lambda: first.state == "completed")
        assert logins == ["private-password", "corrected"] and len(calls) == 1
    finally:
        await queue.close(worker)


@pytest.mark.asyncio
@pytest.mark.parametrize("during_login", [True, False])
async def test_dev_refusal_keeps_credentials_and_resumes(
    setup_queue, monkeypatch, during_login
):
    queue, _, output = setup_queue
    queue.status.mode = "dev"
    attempts, calls = [], []
    allowed = False

    @asynccontextmanager
    async def session(*args, **kwargs):
        attempts.append(kwargs["password"])
        if during_login and not allowed:
            raise DevModeForbiddenError()
        yield object(), object()

    async def execute(*args, **kwargs):
        calls.append(allowed)
        if not allowed:
            raise DevModeForbiddenError()
        return []

    monkeypatch.setattr(cli, "_session", session)
    monkeypatch.setattr(cli, "_execute", execute)
    first = submit(queue)
    worker = asyncio.create_task(queue.run())
    try:
        await eventually(lambda: queue.pause_reason == "DEV unavailable")
        assert first.state == "pending"
        assert not queue.needs_credentials
        assert queue.password == "private-password"
        assert "Authentication could not complete" not in str(output)
        assert "private-password" not in str(output)
        allowed = True
        queue.control(["resume"])
        await eventually(lambda: first.state == "completed")
        assert attempts == ["private-password"] * (2 if during_login else 1)
        assert calls == ([True] if during_login else [False, True])
    finally:
        await queue.close(worker)


@pytest.mark.asyncio
async def test_dev_refusal_after_prior_dispatch_does_not_replay(
    setup_queue, monkeypatch
):
    queue, _, _ = setup_queue

    async def execute(*args, **kwargs):
        raise DevModeForbiddenError(retry_safe=False)

    monkeypatch.setattr(cli, "_execute", execute)
    first = submit(queue)
    worker = asyncio.create_task(queue.run())
    try:
        await eventually(lambda: first.state == "unknown")
        assert queue.pause_reason == "unknown outcome"
        assert not queue.needs_credentials
        assert first not in queue.pending
    finally:
        await queue.close(worker)


@pytest.mark.asyncio
async def test_config_snapshots_survive_deletion_but_uploads_require_source(
    setup_queue, monkeypatch, tmp_path
):
    queue, _, _ = setup_queue
    spec = tmp_path / "workload.yaml"
    spec.write_text("spec: {components: [original]}\n")
    upload = tmp_path / "payload.bin"
    upload.write_bytes(b"original")
    first = submit(queue, f"run create {spec}")
    second = submit(queue, f"storage uplink pvc {upload} remote")
    spec.write_text("spec: {components: [changed]}\n")
    spec.unlink()
    upload.unlink()
    assert first.args.input_spec == {"components": ["original"]}
    assert second.args.input_size == len(b"original")
    assert not hasattr(second.args, "input_bytes")
    with pytest.raises(OSError):
        submit(queue, f"run create {spec}")
    with pytest.raises(ValueError, match="regular file"):
        submit(queue, f"storage uplink pvc {tmp_path} remote")
    with pytest.raises(ValueError, match="Remote path"):
        submit(queue, "storage downlink pvc ../outside /tmp/out")
    assert len(queue.records) == 2
    sent = []

    async def handler(request):
        sent.append(await request.aread())
        return httpx.Response(200)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = cli.CustomerControllerClient(
            http, access_token="token", downlink_base_url="http://downlink"
        )
        with pytest.raises(ValueError, match="not a file"):
            await cli._execute(client, second.args)
    assert sent == []


@pytest.mark.asyncio
async def test_live_output_preserves_input_and_ctrl_c_keeps_execution(
    setup_queue, monkeypatch
):
    queue, _, _ = setup_queue
    status = queue.status
    status.mode = "dev"
    status.invalidate = lambda: None
    started, finish = asyncio.Event(), asyncio.Event()
    calls = []

    async def execute(*args, **kwargs):
        calls.append(args)
        started.set()
        await finish.wait()
        return []

    monkeypatch.setattr(cli, "_execute", execute)
    with create_pipe_input() as pipe:
        session = PromptSession(input=pipe, output=DummyOutput())
        monkeypatch.setattr(cq, "PromptSession", lambda **kwargs: session)
        task = asyncio.create_task(
            cq.queue_prompt(queue.options, status, queue.transport, {})
        )
        try:
            pipe.send_text("storage list\n")
            await asyncio.wait_for(started.wait(), 2)
            pipe.send_text("unfinished")
            await eventually(lambda: session.default_buffer.text == "unfinished")
            pipe.send_bytes(b"\x03")
            await eventually(lambda: session.default_buffer.text == "")
            assert not finish.is_set() and len(calls) == 1
            pipe.send_text("unfinished")
            await eventually(lambda: session.default_buffer.text == "unfinished")
            status.invalidate()
            finish.set()
            await asyncio.sleep(0.05)
            assert session.default_buffer.text == "unfinished"
            pipe.send_bytes(b"\x03")
            await eventually(lambda: session.default_buffer.text == "")
            pipe.send_text("queue list\nquit\n")
            await asyncio.wait_for(task, 2)
            assert len(calls) == 1
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_login_works_from_the_command_prompt(setup_queue, monkeypatch):
    queue, _, _ = setup_queue
    queue.status.invalidate = lambda: None
    update = AsyncMock()
    monkeypatch.setattr(cq.CommandQueue, "update_credentials", update)
    with create_pipe_input() as pipe:
        session = PromptSession(input=pipe, output=DummyOutput())
        monkeypatch.setattr(cq, "PromptSession", lambda **_: session)
        task = asyncio.create_task(
            cq.queue_prompt(queue.options, queue.status, queue.transport, {})
        )
        try:
            pipe.send_text("login\nquit\n")
            await asyncio.wait_for(task, 2)
            assert "login" in session.history.get_strings()
            update.assert_awaited_once_with(None)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_real_session_refresh_partial_command_loss_and_new_budget(
    monkeypatch, tmp_path
):
    import base64
    import ssl

    from omnicloud_cli.gsm_connection import GSMTransport
    from omnicloud_cli.public_login import ISSUER, PublicLogin

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(PublicLogin, "read", lambda self: "fixture-refresh")
    monkeypatch.setattr(PublicLogin, "save", lambda self, token: None)
    monkeypatch.setattr(cli, "_render", lambda *a, **k: None)
    monkeypatch.setattr(cli, "_render_billing", lambda *a, **k: None)
    monkeypatch.setattr(cli, "_remember_run_ids", lambda *a, **k: None)
    monkeypatch.setattr(cli, "_remember_build_ids", lambda *a, **k: None)
    tls = ssl.create_default_context()
    status = SimpleNamespace(
        mode="real", connection="connected", label=lambda: "connected"
    )
    transport = GSMTransport("http://gsm", "real", 0.03, tls)
    await transport.transport.aclose()
    await transport.status_client.aclose()
    transport.status_client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"connection": status.connection})
        )
    )
    paths, budgets = [], []
    token = (
        "header." + base64.urlsafe_b64encode(b'{"tenant_id":"team"}').decode() + ".sig"
    )
    rejected = False

    def respond(request):
        nonlocal rejected
        paths.append(request.url.path)
        budgets.append(transport.remaining)
        if request.url.host == httpx.URL(ISSUER).host:
            return httpx.Response(
                200, json={"access_token": token, "refresh_token": "refresh"}
            )
        if "/customer-controller/" in request.url.path:
            if not rejected:
                rejected = True
                return httpx.Response(401)
            return httpx.Response(200, json={"items": []})
        # The compound billing command has dispatched its first read before losing communication.
        status.connection = "disconnected"
        return httpx.Response(200, json={})

    transport.transport = httpx.MockTransport(respond)
    original_client = httpx.AsyncClient

    def client_factory(*args, **kwargs):
        if kwargs.get("transport") is None:
            kwargs["transport"] = httpx.MockTransport(respond)
        return original_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client_factory)
    options = SimpleNamespace(username="alice", tenant="team", error_policy="continue")
    queue = cq.CommandQueue(
        options,
        status,
        transport,
        {"gsm_url": "http://gsm", "command_transport": transport, "tls_context": tls},
        lambda message: None,
    )

    async def idle():
        await asyncio.Event().wait()

    queue.clock.run = idle
    queue.predictions.run = idle
    first = submit(queue)
    second = submit(queue, "billing usage --enrollment")
    third = submit(queue)
    worker = asyncio.create_task(queue.run())
    try:
        await eventually(lambda: second.state == "unknown")
        assert first.state == "completed" and third.state == "pending"
        assert queue.pause_reason == "unknown outcome"
        assert (
            sum(path.endswith("/protocol/openid-connect/token") for path in paths) == 2
        )
        # Saved sign-in, rejected request, refresh, and retry share the command budget.
        assert budgets[0] >= budgets[1] >= budgets[2] >= budgets[3]
        assert second.context.dispatched == 1
        status.connection = "connected"
        queue.control(["resume"])
        await eventually(lambda: third.state == "completed")
        assert (
            len(paths) == 6
        )  # No whole-command replay or replay of the lost billing read.
        assert budgets[-1] > 0
    finally:
        await queue.close(worker)
        await transport.aclose()


def test_queued_workload_delete_requires_explicit_confirmation(setup_queue):
    queue, _, _ = setup_queue
    with pytest.raises(ValueError, match="requires --yes"):
        submit(queue, "workload delete saved")

    record = submit(queue, "workload delete saved --yes")
    assert record.args.command == "delete-definition"
    assert record.args.definition_name == "saved"
    assert record.args.yes


def test_queued_storage_delete_requires_explicit_confirmation(setup_queue):
    queue, _, _ = setup_queue
    with pytest.raises(ValueError, match="--yes"):
        submit(queue, "storage delete disposable")
    assert not queue.records
    record = submit(queue, "storage delete disposable --yes")
    assert record.args.yes


def test_queued_storage_result_uses_storage_renderer(monkeypatch):
    from omnicloud_cli.command_queue import QueuedCommand
    from omnicloud_cli.presentation import render_record

    render = Mock()
    monkeypatch.setattr(cli, "_render", render)
    args = cli._command_parser().parse_args(["storage", "summary"])
    record = QueuedCommand(1, args, result={"volumeCount": 0})
    render_record(record, cli.console)
    assert render.call_args.kwargs.get("storage_action") == "summary"


async def test_switch_during_active_command_captures_next_mode(
    setup_queue, monkeypatch
):
    queue, _, _ = setup_queue
    queue.status.connection = "connected"
    entered, release = asyncio.Event(), asyncio.Event()
    modes = []

    async def execute(*args, **kwargs):
        record = next(r for r in queue.records if r.args is args[1])
        modes.append(record.mode)
        if len(modes) == 1:
            entered.set()
            await release.wait()
            assert queue.active.mode == modes[0]
        return []

    monkeypatch.setattr(cli, "_execute", execute)
    first, second = submit(queue), submit(queue)
    worker = asyncio.create_task(queue.run())
    try:
        await entered.wait()
        original = first.mode
        selected = queue.toggle_mode()
        assert selected != original
        assert first.mode == second.mode == original
        third = submit(queue)
        assert third.mode == selected
        await eventually(lambda: third.state == "completed")
        assert first.state == "active" and second.state == "pending"
        release.set()
        await eventually(lambda: second.state == "completed")
        assert modes == [original, selected, original]
    finally:
        release.set()
        await queue.close(worker)


def test_queue_status_shares_its_corresponding_link_row(setup_queue):
    import time

    queue, _, _ = setup_queue
    queue.footer_width = lambda: 160
    queue.clients = (object(), object())
    queue.predictions.received = time.monotonic()
    window = {
        "station": "Punta Arenas",
        "start": "2026-05-26T16:09:00Z",
        "end": "2026-05-26T16:12:00Z",
    }
    queue.predictions.value = {
        "status": "current",
        "simulation_time": "2026-05-26T16:10:00Z",
        "bands": {"sband": window, "xband": window},
    }
    for identifier, name in enumerate(("commands", "uplink", "downlink"), 1):
        queue.queues[(queue.status.mode, name)].active = cq.QueuedCommand(
            identifier,
            SimpleNamespace(),
            state="active",
            queue_name=name,
            mode="real",
        )
    queue.queues[(queue.status.mode, "downlink")].pause_reason = "outcome unknown"
    rows = queue.label().splitlines()
    assert len(rows) == 4
    assert rows[0].startswith("REAL") and "SIM" in rows[0]
    assert "GEO ISL" in rows[1] and "#1 commands" in rows[1]
    assert "SBand ●" in rows[2] and "#2 uplink" in rows[2]
    assert "XBand ●" in rows[3] and "#3 downlink" in rows[3]
    assert "outcome unknown" in rows[3] and "outcome unknown" not in rows[2]
    for row in rows[2:4]:
        assert "GEO ISL" not in row
        assert "16:09 -> 16:12 UTC" in row and "Punta Arenas" in row
    assert all("REAL" not in row and "DEV" not in row for row in rows[1:])
    from omnicloud_cli.transfer_progress import TransferProgress

    for name in ("uplink", "downlink"):
        queue.queues[(queue.status.mode, name)].active.transfer = TransferProgress(
            name, 0, 65536, "waiting_channel"
        )
    rows = queue.label().splitlines()
    assert rows[2].index("[") == rows[3].index("[")

    def separators(row):
        return [i for i, char in enumerate(row) if char == "|"]

    assert separators(rows[2]) == separators(rows[3])
    assert separators(rows[1]) == separators(rows[2])[: len(separators(rows[1]))]
    assert rows[2].index("]") == rows[3].index("]")
    assert all(
        "waiting" in row and "waiting S-band" not in row and "waiting X-band" not in row
        for row in rows[2:]
    )


def test_band_queue_state_remains_visible_when_forecasts_are_unavailable(setup_queue):
    queue, _, _ = setup_queue
    queue.footer_width = lambda: 80
    rows = queue.label().splitlines()
    assert len(rows) == 4
    assert "SBand ◌" in rows[2] and "uplink" in rows[2]
    assert "XBand ◌" in rows[3] and "downlink" in rows[3]
    assert all(len(row) <= 80 for row in rows)


async def test_six_mode_queues_bypass_active_real_work_and_keep_fifo(
    setup_queue, monkeypatch, tmp_path
):
    queue, logins, _ = setup_queue
    queue.render = lambda record: None
    source = tmp_path / "input"
    source.write_bytes(b"payload")
    release = {key: asyncio.Event() for key in queue.queues}
    calls = {key: [] for key in queue.queues}
    running = {key: 0 for key in queue.queues}

    @asynccontextmanager
    async def session(*args, **kwargs):
        logins.append(kwargs)
        yield kwargs["mode"], object()

    async def execute(mode, args, **kwargs):
        name = getattr(args, "storage_command", "commands")
        name = name if name in {"uplink", "downlink"} else "commands"
        key = mode, name
        running[key] += 1
        assert running[key] == 1
        calls[key].append(args)
        try:
            await release[key].wait()
            return {}
        finally:
            running[key] -= 1

    monkeypatch.setattr(cli, "_session", session)
    monkeypatch.setattr(cli, "_execute", execute)
    records = {}
    worker = asyncio.create_task(queue.run())
    try:
        for mode in ("real", "dev"):
            queue.status.mode = mode
            for name, command in {
                "commands": "storage list",
                "uplink": f"storage uplink pvc {source} {mode}",
                "downlink": f"storage downlink pvc remote {tmp_path / mode}",
            }.items():
                records[mode, name] = [submit(queue, command), submit(queue, command)]
            await eventually(
                lambda: (
                    sum(bool(v) for v in calls.values())
                    == (3 if mode == "real" else 6)
                )
            )
        assert all(
            pair[0].state == "active" and pair[1].state == "pending"
            for pair in records.values()
        )
        assert len({id(pair[0].context) for pair in records.values()}) == 6
        for mode in ("dev", "real"):
            for name in ("commands", "uplink", "downlink"):
                release[mode, name].set()
            await eventually(
                lambda: all(
                    pair[1].state == "completed"
                    for key, pair in records.items()
                    if key[0] == mode
                )
            )
            if mode == "dev":
                assert all(
                    pair[0].state == "active"
                    for key, pair in records.items()
                    if key[0] == "real"
                )
        assert all(
            calls[key] == [r.args for r in pair] for key, pair in records.items()
        )
        assert len(logins) == 2
    finally:
        await queue.close(worker)


def test_mode_scoped_controls_and_global_listing(setup_queue):
    queue, _, output = setup_queue
    real = submit(queue)
    queue.toggle_mode()
    dev = submit(queue)
    queue.control(["pause"])
    assert all(
        q.pause_reason == ("user" if q.mode == "dev" else None)
        for q in queue.queues.values()
    )
    queue.control(["pause", "commands", "--mode", "real"])
    assert queue.queues["real", "commands"].pause_reason == "user"
    output.clear()
    queue.control(["list"])
    assert [line.split()[0] for line in output] == [f"#{real.id}", f"#{dev.id}"]
    output.clear()
    queue.control(["list", "--mode", "dev"])
    assert len(output) == 1 and output[0].startswith(f"#{dev.id}")
    queue.control(["clear"])
    assert dev.state == "canceled" and real.state == "pending"
    queue.control(["resume", "--mode", "all"])
    assert all(q.pause_reason is None for q in queue.queues.values())
    queue.control(["clear", "--mode", "real"])
    assert real.state == "canceled"
    with pytest.raises(ValueError):
        queue.control(["login"])


async def test_login_preserves_unknown_pause_and_does_not_resume(setup_queue):
    queue, _, _ = setup_queue
    queue.queues["real", "commands"].pause_reason = "unknown outcome"
    queue.needs_credentials = True
    queue.begin_login()
    try:
        await queue.update_credentials("corrected")
    finally:
        queue.login_pending = False
    assert not queue.needs_credentials
    assert queue.queues["real", "commands"].pause_reason == "unknown outcome"
    assert all(q.pause_reason for q in queue.queues.values())
    queue.toggle_mode()
    queue.control(["resume"])
    assert all(q.pause_reason is None for q in queue.queues.values() if q.mode == "dev")
    assert queue.queues["real", "commands"].pause_reason == "unknown outcome"
    active = submit(queue)
    queue.queues["dev", "commands"].active = active
    with pytest.raises(ValueError, match="all active operations"):
        queue.begin_login()


async def test_unknown_real_outcome_and_cancellation_do_not_block_dev(
    setup_queue, monkeypatch
):
    queue, _, _ = setup_queue
    queue.render = lambda record: None
    failed = False

    async def execute(*args, **kwargs):
        nonlocal failed
        if not failed:
            failed = True
            raise RuntimeError("Outcome unknown: response lost")
        return {}

    monkeypatch.setattr(cli, "_execute", execute)
    first, second = submit(queue), submit(queue)
    worker = asyncio.create_task(queue.run())
    try:
        await eventually(lambda: first.state == "unknown")
        queue.toggle_mode()
        dev = submit(queue)
        await eventually(lambda: dev.state == "completed")
        assert second.state == "pending"
        queue.control(["resume"])
        assert queue.queues["real", "commands"].pause_reason == "unknown outcome"
        queue.control(["cancel", str(second.id)])
        assert second.state == "canceled"
        queue.control(["resume", "--mode", "all"])
        assert first.state == "unknown"
    finally:
        await queue.close(worker)


async def test_authentication_blocks_both_modes_without_erasing_unknown(
    setup_queue, monkeypatch
):
    queue, _, _ = setup_queue
    queue.queues["real", "downlink"].pause_reason = "unknown outcome"

    @asynccontextmanager
    async def session(*args, **kwargs):
        raise AuthenticationError("rejected")
        yield

    execute = Mock()
    monkeypatch.setattr(cli, "_session", session)
    monkeypatch.setattr(cli, "_execute", execute)
    real = submit(queue)
    worker = asyncio.create_task(queue.run())
    try:
        await eventually(lambda: queue.needs_credentials)
        queue.toggle_mode()
        dev = submit(queue)
        await asyncio.sleep(0.03)
        assert real.state == dev.state == "pending"
        assert not execute.called
        assert queue.queues["real", "downlink"].pause_reason == "unknown outcome"
        with pytest.raises(ValueError, match="login"):
            queue.control(["resume", "--mode", "all"])
    finally:
        await queue.close(worker)


async def test_shutdown_accounts_for_six_active_and_pending_operations(
    setup_queue, monkeypatch, tmp_path
):
    queue, _, _ = setup_queue
    source = tmp_path / "input"
    source.write_bytes(b"payload")

    async def execute(*args, **kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr(cli, "_execute", execute)
    pairs = []
    for mode in ("real", "dev"):
        queue.status.mode = mode
        for command in [
            "storage list",
            f"storage uplink pvc {source} remote",
            f"storage downlink pvc remote {tmp_path / mode}",
        ]:
            pairs.append((submit(queue, command), submit(queue, command)))
    worker = asyncio.create_task(queue.run())
    try:
        await eventually(lambda: all(a.state == "active" for a, _ in pairs))
        pairs[0][0].context.service_started = True
        pairs[-1][0].context.service_started = True
        await queue.close(worker)
        assert [a.state for a, _ in pairs] == [
            "unknown",
            "canceled",
            "canceled",
            "canceled",
            "canceled",
            "unknown",
        ]
        assert all(b.state == "canceled" for _, b in pairs)
        assert all(q.active is None for q in queue.queues.values())
        assert worker.done()
    finally:
        await queue.close(worker)


@pytest.mark.parametrize("width", [60, 79, 80, 100, 120, 160])
def test_footer_columns_stay_fixed_across_transfer_and_pause_changes(
    setup_queue, width
):
    from prompt_toolkit.utils import get_cwidth

    from omnicloud_cli.transfer_progress import TransferProgress

    queue, _, _ = setup_queue
    queue.footer_width = lambda: width

    def forecast(band, available):
        return [
            ("", "SBand " if band == "sband" else "XBand "),
            ("ansigreen", "●"),
            ("", " PASS: Station 東京"),
        ]

    queue.predictions.band_fragments = forecast

    def boundaries():
        rows = queue.label().splitlines()[1:]
        assert all(get_cwidth(row) <= width for row in rows)
        return [
            [get_cwidth(row[:i]) for i, char in enumerate(row) if char == "|"]
            for row in rows
        ]

    idle = boundaries()
    state = queue.queues["real", "downlink"]
    state.active = SimpleNamespace(id=12345678901234567890, transfer=None, context=None)
    for phase in (
        "fetching",
        "waiting_channel",
        "simulating",
        "receiving",
        "saving",
        "complete",
    ):
        state.active.transfer = TransferProgress("downlink", 500, 1000, phase)
        assert boundaries() == idle
    state.pause_reason = "authentication needs attention " * 5
    assert boundaries() == idle
    if width >= 80:
        rows = queue.label().splitlines()
        assert rows[2].index("PASS") == rows[3].index("PASS")
    state.active = None
    state.pause_reason = None
    assert boundaries() == idle


@pytest.mark.parametrize("words", [["oops"], ["real", "dev"], ["dev", "extra"]])
def test_mode_usage_keeps_selection_and_records(setup_queue, words):
    queue, _, output = setup_queue
    record = submit(queue)
    with pytest.raises(ValueError, match="Usage: mode"):
        queue.mode_command(words)
    assert queue.status.mode == record.mode == "real"
    queue.mode_command([])
    assert output[-1] == "Selected mode: REAL."
    queue.mode_command(["dev"])
    assert queue.status.mode == "dev" and record.mode == "real"
    queue.mode_command(["real"])
    assert queue.status.mode == "real"


async def test_inline_mode_commands_and_shortcut_preserve_active_operation(
    setup_queue, monkeypatch
):
    queue, _, output = setup_queue
    queue.status.invalidate = lambda: None
    entered, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def execute(*args, **kwargs):
        calls.append(args)
        entered.set()
        await release.wait()
        return {"items": []}

    monkeypatch.setattr(cli, "_execute", execute)
    created = []
    original = cq.CommandQueue

    def make_queue(*args, **kwargs):
        instance = original(*args, **kwargs)
        created.append(instance)
        return instance

    monkeypatch.setattr(cq, "CommandQueue", make_queue)
    with create_pipe_input() as pipe:
        sessions = []

        def session_factory(**kwargs):
            session = PromptSession(input=pipe, output=DummyOutput(), **kwargs)
            sessions.append(session)
            return session

        monkeypatch.setattr(cq, "PromptSession", session_factory)
        task = asyncio.create_task(
            cq.queue_prompt(queue.options, queue.status, queue.transport, {})
        )
        try:
            await eventually(lambda: sessions)
            pipe.send_text("mode dev\nstorage list\n")
            await asyncio.wait_for(entered.wait(), 3)
            active = created[0].records[0]
            pipe.send_text("mode real\nmode\nmode typo\n")
            await eventually(lambda: queue.status.mode == "real")
            assert active.mode == "dev" and active.state == "active"
            pipe.send_bytes(b"\x00")
            await eventually(lambda: queue.status.mode == "dev")
            assert active.mode == "dev" and len(calls) == 1
            release.set()
            await eventually(lambda: active.state == "completed")
            pipe.send_text("mode real\nquit\n")
            await asyncio.wait_for(task, 3)
        finally:
            release.set()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_activity_tracks_captured_mode_waits_and_run_acceptance(
    setup_queue, monkeypatch, tmp_path
):
    from omnicloud_cli.activity import ActivityRecorder, list_activity

    queue, _, _ = setup_queue
    spacecraft = "thor-devkit-stable"
    history = tmp_path / "activity" / "history.sqlite3"
    queue.activity = ActivityRecorder(spacecraft, history)
    queue.render = lambda record: None
    release = asyncio.Event()

    async def execute(_client, _args, **_kwargs):
        queued.context.waiting = True
        queue.notify()
        await release.wait()
        queued.context.waiting = False
        queue.notify()
        return {"run": {"runId": "run-accepted", "phase": "Pending"}}

    monkeypatch.setattr(cli, "_execute", execute)
    monkeypatch.setattr(cli.import_completion, "remember", lambda *_args: None)
    workload = tmp_path / "workload.yaml"
    workload.write_text("spec: {components: []}\n")
    queued = queue.submit(
        cli._command_parser().parse_args(["run", "create", str(workload)])
    )
    queue.status.mode = "dev"

    def summaries():
        try:
            return list_activity(spacecraft, path=history)
        except RuntimeError:
            return []

    def has_state(state):
        return any(row["state"] == state for row in summaries())

    worker = asyncio.create_task(queue.run())
    try:
        await eventually(lambda: has_state("waiting_for_contact"))
        assert summaries()[0]["mode"] == "real"
        release.set()
        await eventually(lambda: has_state("completed"))
        row = summaries()[0]
        assert row["operation"] == "run create"
        assert row["source"] == "interactive"
        assert row["run_id"] == "run-accepted"
    finally:
        await queue.close(worker)
        queue.activity.close()


async def test_inline_shell_opens_selected_dashboard_without_dispatch(setup_queue, monkeypatch):
    queue, _, _ = setup_queue
    queue.status.invalidate = lambda: None
    queue.options.gsm_url = "https://ground-example.public.dphispace.com"
    queue.options.dashboard_path = "/grafana/example/"
    browser = Mock(return_value=True)
    monkeypatch.setattr(cli.webbrowser, "open_new_tab", browser)
    monkeypatch.setattr(cq.CommandQueue, "submit", lambda *_: pytest.fail("unexpected dispatch"))
    with create_pipe_input() as pipe:
        session = PromptSession(input=pipe, output=DummyOutput())
        monkeypatch.setattr(cq, "PromptSession", lambda **_: session)
        pipe.send_text("dashboard\nquit\n")
        await asyncio.wait_for(
            cq.inline_queue_prompt(queue.options, queue.status, queue.transport, {}), 2
        )
    browser.assert_called_once_with(queue.options.gsm_url + queue.options.dashboard_path)
