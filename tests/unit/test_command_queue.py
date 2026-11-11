"""Queue lifecycle and terminal integration without a live GSM."""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from prompt_toolkit import PromptSession
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from omnicloud_cli import command_line as cli
from omnicloud_cli import command_queue as cq
from omnicloud_cli import credentials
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
        mode="realistic",
        connection="disconnected",
        label=lambda: "communication: disconnected",
    )
    output = []
    transport = Mock()
    options = SimpleNamespace(username="alice", tenant="team", error_policy="fail")
    queue = cq.CommandQueue(options, status, transport, {}, output.append)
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
        assert queue.transport.begin_command.call_count == 3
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
        await queue.close(worker)
        assert fourth.state == "unknown" and fifth.state == "canceled"
        assert any("remote work may have taken effect" in item for item in output)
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
async def test_login_password_stays_out_of_command_history(setup_queue, monkeypatch):
    queue, _, _ = setup_queue
    queue.status.invalidate = lambda: None
    sessions = []
    with create_pipe_input() as pipe:

        def session_factory(**kwargs):
            session = PromptSession(
                input=kwargs.pop("input", pipe),
                output=kwargs.pop("output", DummyOutput()),
                **kwargs,
            )
            sessions.append(session)
            return session

        monkeypatch.setattr(cq, "PromptSession", session_factory)
        monkeypatch.setattr(credentials, "PromptSession", session_factory)
        task = asyncio.create_task(
            cq.queue_prompt(queue.options, queue.status, queue.transport, {})
        )
        try:
            pipe.send_text("queue login\n")
            await eventually(lambda: len(sessions) == 2 and sessions[1].app.is_running)
            pipe.send_text("super-secret-password\n")
            await eventually(lambda: sessions[0].app.is_running)
            pipe.send_text("quit\n")
            await asyncio.wait_for(task, 2)
            assert "super-secret-password" not in list(
                sessions[0].history.get_strings()
            )
            assert list(sessions[1].history.get_strings()) == []
            assert "queue login" in list(sessions[0].history.get_strings())
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_real_session_refresh_partial_command_loss_and_new_budget(monkeypatch):
    import base64
    import ssl

    from omnicloud_cli.gsm_connection import GSMTransport

    monkeypatch.setenv("KEYCLOAK_PASSWORD", "secret")
    monkeypatch.setattr(cli, "_render", lambda *a, **k: None)
    monkeypatch.setattr(cli, "_render_billing", lambda *a, **k: None)
    monkeypatch.setattr(cli, "_remember_run_ids", lambda *a, **k: None)
    monkeypatch.setattr(cli, "_remember_build_ids", lambda *a, **k: None)
    tls = ssl.create_default_context()
    status = SimpleNamespace(
        mode="realistic", connection="connected", label=lambda: "connected"
    )
    transport = GSMTransport("http://gsm", "realistic", 0.03, tls)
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
        if "/keycloak/" in request.url.path:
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
    options = SimpleNamespace(username="alice", tenant="team", error_policy="continue")
    queue = cq.CommandQueue(
        options,
        status,
        transport,
        {"gsm_url": "http://gsm", "command_transport": transport, "tls_context": tls},
        lambda message: None,
    )
    first = submit(queue)
    second = submit(queue, "billing usage --enrollment")
    third = submit(queue)
    worker = asyncio.create_task(queue.run())
    try:
        await eventually(lambda: second.state == "unknown")
        assert first.state == "completed" and third.state == "pending"
        assert queue.pause_reason == "unknown outcome"
        assert sum("/keycloak/" in path for path in paths) == 2
        # Login, rejected request, refresh, retry share the first command's budget.
        assert budgets[0] > budgets[1] > budgets[2] > budgets[3]
        assert transport.dispatched == 1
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
        modes.append(queue.active.mode)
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
        assert first.mode == original and second.mode is None
        assert original.upper() in queue.label()
        release.set()
        await eventually(lambda: second.state == "completed")
        assert modes == [original, selected]
        assert queue.transport.begin_command.call_args_list[0].kwargs == {
            "mode": original
        }
        assert queue.transport.begin_command.call_args_list[1].kwargs == {
            "mode": selected
        }
    finally:
        release.set()
        await queue.close(worker)
