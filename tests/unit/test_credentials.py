"""Startup credentials stay masked, in memory, and separate from command output."""

import argparse
import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from prompt_toolkit import PromptSession
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from omnicloud_cli import command_line as cli
from omnicloud_cli import command_queue as cq
from omnicloud_cli import credentials


async def eventually(predicate):
    async with asyncio.timeout(3):
        while not predicate():
            await asyncio.sleep(0.005)


class RecordingOutput(DummyOutput):
    def __init__(self):
        self.text = []

    def write(self, data):
        self.text.append(data)

    def write_raw(self, data):
        self.text.append(data)


async def test_environment_password_skips_prompt(monkeypatch):
    monkeypatch.setenv("KEYCLOAK_PASSWORD", "from-environment")
    monkeypatch.setattr(
        credentials, "PromptSession", lambda **kwargs: pytest.fail("must not prompt")
    )
    assert await credentials.read_password() == "from-environment"


async def test_noninteractive_requires_environment(monkeypatch):
    monkeypatch.delenv("KEYCLOAK_PASSWORD", raising=False)
    monkeypatch.setattr(credentials.sys, "stdin", SimpleNamespace(isatty=lambda: False))
    with pytest.raises(ValueError, match="KEYCLOAK_PASSWORD"):
        await credentials.read_password()


async def test_masking_empty_input_and_no_password_history(monkeypatch, capsys):
    # Correction must ignore an existing environment password and use the same masked reader.
    monkeypatch.setenv("KEYCLOAK_PASSWORD", "old-password")
    sessions = []
    output = RecordingOutput()
    with create_pipe_input() as pipe:

        def factory(**kwargs):
            session = PromptSession(**kwargs)
            sessions.append(session)
            return session

        monkeypatch.setattr(credentials, "PromptSession", factory)
        task = asyncio.create_task(
            credentials.read_password(use_environment=False, input=pipe, output=output)
        )
        try:
            await eventually(lambda: sessions and sessions[0].app.is_running)
            pipe.send_text("\n")
            await asyncio.sleep(0.05)
            assert not task.done()
            pipe.send_text("secret")
            await eventually(lambda: sessions[0].default_buffer.text == "secret")
            await asyncio.sleep(0.05)
            assert "secret" not in "".join(output.text)
            assert "".join(output.text).count("*") >= len("secret")
            pipe.send_text("\n")
            assert await asyncio.wait_for(task, 2) == "secret"
            assert list(sessions[0].history.get_strings()) == []
            captured = capsys.readouterr()
            assert "Password must not be empty" in captured.err
            assert "secret" not in captured.out + captured.err
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_default_prompt_output_is_stderr(monkeypatch):
    monkeypatch.delenv("KEYCLOAK_PASSWORD", raising=False)
    monkeypatch.setattr(credentials.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    seen = []
    output = DummyOutput()
    monkeypatch.setattr(
        credentials,
        "create_output",
        lambda **kwargs: seen.append(kwargs["stdout"]) or output,
    )
    monkeypatch.setattr(
        credentials,
        "PromptSession",
        lambda **kwargs: SimpleNamespace(prompt_async=AsyncMock(return_value="secret")),
    )
    assert await credentials.read_password() == "secret"
    assert seen == [credentials.sys.stderr]


@pytest.mark.parametrize("mode", ["dev", "realistic"])
async def test_public_sign_in_precedes_shell(monkeypatch, mode):
    events = []
    options = SimpleNamespace(
        gsm_url="http://gsm",
        mode=mode,
        insecure=False,
        command=None,
        username="alice",
        tenant="team",
        connection_timeout=1,
        request_timeout=120,
    )

    status = SimpleNamespace(
        connection="disconnected",
        mode=mode,
        label=lambda: "offline",
        client=SimpleNamespace(aclose=AsyncMock()),
        run=AsyncMock(),
    )

    def status_factory(*args):
        events.append("status")
        return status

    async def prompt(args, observed, transport, session_options):
        events.append("shell")
        assert observed is status
        assert session_options["authenticated_clients"] is clients
        assert "password" not in session_options
        assert "password" not in vars(args)
        assert transport.dispatched == 0

    monkeypatch.setattr(cli, "GSMStatus", status_factory)
    monkeypatch.setattr(cq, "queue_prompt", prompt)
    clients = (object(), object())

    @asynccontextmanager
    async def session(*args, **kwargs):
        assert "password" not in kwargs
        events.append("login")
        yield clients
        events.append("logout")

    monkeypatch.setattr(cli, "_session", session)
    assert await cli._run(options) == 0
    assert events == ["status", "login", "shell", "logout"]
    status.client.aclose.assert_awaited_once()


async def test_interrupted_public_sign_in_closes_status(monkeypatch):
    status = SimpleNamespace(
        client=SimpleNamespace(aclose=AsyncMock()), run=AsyncMock()
    )
    monkeypatch.setattr(cli, "GSMStatus", lambda *args: status)

    async def interrupted(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_session", interrupted)
    with pytest.raises(KeyboardInterrupt):
        await cli._run(SimpleNamespace(gsm_url=cli.GROUND, command=None, mode="dev"))
    status.client.aclose.assert_awaited_once()


@pytest.mark.parametrize("mode", ["dev", "realistic"])
async def test_startup_credentials_dispatch_without_login_or_resume(monkeypatch, mode):
    from contextlib import asynccontextmanager

    monkeypatch.delenv("KEYCLOAK_PASSWORD", raising=False)
    monkeypatch.setattr(cli, "_render", lambda *args, **kwargs: None)
    monkeypatch.setattr(cli, "_remember_run_ids", lambda *args, **kwargs: None)
    monkeypatch.setattr(cli, "_remember_build_ids", lambda *args, **kwargs: None)
    status = SimpleNamespace(
        connection="disconnected",
        mode=mode,
        label=lambda: "offline",
        client=SimpleNamespace(aclose=AsyncMock()),
        run=AsyncMock(),
    )
    monkeypatch.setattr(cli, "GSMStatus", lambda *args: status)
    calls = []

    @asynccontextmanager
    async def session(*args, **kwargs):
        assert "password" not in kwargs
        calls.append("authenticate")
        yield object(), object()

    async def execute(*args, **kwargs):
        calls.append("execute")
        return {"items": []}

    monkeypatch.setattr(cli, "_session", session)
    monkeypatch.setattr(cli, "_execute", execute)
    options = cli._parser().parse_args(
        ["--gsm-url", cli.GROUND, "--mode", mode],
        namespace=argparse.Namespace(username=None, tenant=None, request_timeout=120),
    )
    with create_pipe_input() as pipe:
        terminal = PromptSession(input=pipe, output=DummyOutput())
        monkeypatch.setattr(cq, "PromptSession", lambda **kwargs: terminal)
        task = asyncio.create_task(cli._run(options))
        try:
            pipe.send_text("storage list\n")
            await eventually(lambda: terminal.app.is_running)
            await eventually(lambda: calls == ["authenticate", "execute"])
            pipe.send_text("quit\n")
            assert await asyncio.wait_for(task, 2) == 0
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_one_shot_json_with_public_sign_in(monkeypatch, capsys):
    import json

    status = SimpleNamespace(
        label=lambda: "dev", run=AsyncMock(), client=SimpleNamespace(aclose=AsyncMock())
    )
    monkeypatch.setattr(cli, "GSMStatus", lambda *args: status)

    @asynccontextmanager
    async def session(username, tenant, **kwargs):
        assert (username, tenant) == (None, None)
        assert "password" not in kwargs
        yield (
            SimpleNamespace(list_storage_volumes=AsyncMock(return_value={"items": []})),
            object(),
        )

    monkeypatch.setattr(cli, "_session", session)
    options = cli._parser().parse_args(
        ["--endpoint", cli.GROUND, "--dev", "--json", "storage", "list"],
        namespace=argparse.Namespace(username=None, tenant=None, request_timeout=120),
    )
    assert await cli._run(options) == 0
    assert json.loads(capsys.readouterr().out) == {"items": []}


@pytest.mark.parametrize("key", [b"\x03", b"\x04"])
async def test_password_prompt_interrupt_keys(key):
    with create_pipe_input() as pipe:

        async def read():
            try:
                await credentials.read_password(
                    use_environment=False, input=pipe, output=DummyOutput()
                )
            except (KeyboardInterrupt, EOFError) as error:
                return type(error)

        task = asyncio.create_task(read())
        pipe.send_bytes(key)
        assert await asyncio.wait_for(task, 2) is (
            KeyboardInterrupt if key == b"\x03" else EOFError
        )
