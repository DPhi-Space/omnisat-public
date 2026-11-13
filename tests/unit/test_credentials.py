"""Startup credentials stay masked, in memory, and separate from command output."""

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
async def test_startup_authentication_precedes_shell_and_discards_password(
    monkeypatch, mode
):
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

    async def read():
        events.append("password")
        return "captured-password"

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

    monkeypatch.setattr(cli, "read_password", read)
    monkeypatch.setattr(cli, "GSMStatus", status_factory)
    monkeypatch.setattr(cq, "queue_prompt", prompt)
    clients = (object(), object())

    @asynccontextmanager
    async def session(*args, **kwargs):
        assert kwargs["password"] == "captured-password"
        events.append("login")
        yield clients
        events.append("logout")

    monkeypatch.setattr(cli, "_session", session)
    assert await cli._run(options) == 0
    assert events == ["password", "status", "login", "shell", "logout"]
    status.client.aclose.assert_awaited_once()


@pytest.mark.parametrize("interruption", [EOFError, KeyboardInterrupt])
async def test_interrupted_startup_does_not_start_polling(monkeypatch, interruption):
    async def read():
        raise interruption

    monkeypatch.setattr(cli, "read_password", read)
    monkeypatch.setattr(
        cli, "GSMStatus", lambda *args: pytest.fail("no polling before credentials")
    )
    options = SimpleNamespace(gsm_url="http://gsm", command=None)
    if interruption is EOFError:
        assert await cli._run(options) == 0
    else:
        with pytest.raises(KeyboardInterrupt):
            await cli._run(options)


@pytest.mark.parametrize("mode", ["dev", "realistic"])
async def test_startup_credentials_dispatch_without_login_or_resume(monkeypatch, mode):
    from contextlib import asynccontextmanager

    monkeypatch.delenv("KEYCLOAK_PASSWORD", raising=False)
    monkeypatch.setattr(
        cli, "read_password", AsyncMock(return_value="startup-password")
    )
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
        assert kwargs["password"] == "startup-password"
        calls.append("authenticate")
        yield object(), object()

    async def execute(*args, **kwargs):
        calls.append("execute")
        return {"items": []}

    monkeypatch.setattr(cli, "_session", session)
    monkeypatch.setattr(cli, "_execute", execute)
    options = cli._parser().parse_args(
        ["alice", "team", "--gsm-url", "http://gsm", "--mode", mode]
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


async def test_one_shot_json_with_real_password_reader(monkeypatch, capsys):
    import json
    from contextlib import asynccontextmanager

    monkeypatch.delenv("KEYCLOAK_PASSWORD", raising=False)
    monkeypatch.setattr(cli, "_remember_run_ids", lambda *args, **kwargs: None)
    monkeypatch.setattr(cli, "_remember_build_ids", lambda *args, **kwargs: None)
    status = SimpleNamespace(
        label=lambda: "dev", run=AsyncMock(), client=SimpleNamespace(aclose=AsyncMock())
    )
    monkeypatch.setattr(cli, "GSMStatus", lambda *args: status)

    @asynccontextmanager
    async def session(*args, **kwargs):
        assert kwargs["password"] == "secret"
        yield (
            SimpleNamespace(list_storage_volumes=AsyncMock(return_value={"items": []})),
            object(),
        )

    monkeypatch.setattr(cli, "_session", session)
    with create_pipe_input() as pipe:

        async def read():
            return await credentials.read_password(input=pipe)

        monkeypatch.setattr(cli, "read_password", read)
        pipe.send_text("secret\n")
        options = cli._parser().parse_args(
            [
                "alice",
                "team",
                "--gsm-url",
                "http://gsm",
                "--dev",
                "--json",
                "storage",
                "list",
            ]
        )
        assert await cli._run(options) == 0
        captured = capsys.readouterr()
        assert json.loads(captured.out) == {"items": []}
        assert "Password:" in captured.err
        assert "secret" not in captured.out + captured.err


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
