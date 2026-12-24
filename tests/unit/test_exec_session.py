import asyncio
import io
import json
import os
import signal
import ssl
from pathlib import Path
from types import SimpleNamespace

import pytest
from websockets.asyncio.client import ClientConnection
from websockets.asyncio.server import serve

from omnicloud_cli import command_line, exec_session


class FakeTerminal:
    def __init__(self, fd: int, *, tty: bool = True):
        self._fd = fd
        self._tty = tty
        self.buffer = io.BytesIO()

    def isatty(self) -> bool:
        return self._tty

    def fileno(self) -> int:
        return self._fd


class FakeTermios:
    TCSADRAIN = 1

    def __init__(self):
        self.restored: list[tuple[int, int, object]] = []

    def tcgetattr(self, fd: int) -> object:
        return ["saved", fd]

    def tcsetattr(self, fd: int, when: int, attributes: object) -> None:
        self.restored.append((fd, when, attributes))


class FakeTty:
    def __init__(self):
        self.raw: list[int] = []

    def setraw(self, fd: int) -> None:
        self.raw.append(fd)


@pytest.fixture
def terminal(monkeypatch):
    read_fd, write_fd = os.pipe()
    fake_termios = FakeTermios()
    fake_tty = FakeTty()
    monkeypatch.setattr(exec_session, "termios", fake_termios)
    monkeypatch.setattr(exec_session, "tty", fake_tty)
    monkeypatch.setattr(
        exec_session.os, "get_terminal_size", lambda _fd: os.terminal_size((120, 40))
    )
    stdin = FakeTerminal(read_fd)
    stdout = FakeTerminal(99)
    yield stdin, stdout, write_fd, fake_termios, fake_tty
    os.close(read_fd)
    os.close(write_fd)


def assert_restored(fake_termios: FakeTermios, fake_tty: FakeTty, fd: int) -> None:
    assert fake_tty.raw == [fd]
    assert fake_termios.restored == [(fd, FakeTermios.TCSADRAIN, ["saved", fd])]


async def run_against(handler, stdin, stdout, **serve_kwargs):
    async with serve(
        handler, "127.0.0.1", 0, subprotocols=["omnisat.exec.v1"], **serve_kwargs
    ) as server:
        port = server.sockets[0].getsockname()[1]
        url = exec_session.exec_url(
            f"http://127.0.0.1:{port}/customer-controller",
            "run-1",
            component="main",
            command=["/bin/bash", "-l"],
        )
        return await exec_session.run_exec(
            url,
            access_token="token-1",
            ssl_context=ssl.create_default_context(),
            stdin=stdin,
            stdout=stdout,
        )


def test_exec_url_maps_scheme_and_repeats_command_in_order():
    assert exec_session.exec_url(
        "https://api.dphi.space/customer-controller/",
        "run-1",
        component="main",
        command=["sh", "-c", "echo hi"],
    ) == (
        "wss://api.dphi.space/customer-controller/api/v1/workloads/runs/run-1/exec"
        "?componentName=main&command=sh&command=-c&command=echo+hi"
    )
    assert exec_session.exec_url("http://localhost:8000", "run-1") == (
        "ws://localhost:8000/api/v1/workloads/runs/run-1/exec"
    )
    with pytest.raises(ValueError, match="scheme"):
        exec_session.exec_url("ftp://example", "run-1")


async def test_handshake_sends_token_subprotocol_query_and_initial_resize(terminal):
    stdin, stdout, _, fake_termios, fake_tty = terminal
    seen: dict = {}

    async def handler(websocket):
        seen["path"] = websocket.request.path
        seen["authorization"] = websocket.request.headers["Authorization"]
        seen["subprotocol"] = websocket.subprotocol
        seen["first"] = json.loads(await websocket.recv())
        await websocket.send(json.dumps({"type": "session", "id": "s-1"}))
        await websocket.send(json.dumps({"type": "exit", "code": 0}))

    assert await run_against(handler, stdin, stdout) == 0
    assert seen == {
        "path": "/customer-controller/api/v1/workloads/runs/run-1/exec"
        "?componentName=main&command=%2Fbin%2Fbash&command=-l",
        "authorization": "Bearer token-1",
        "subprotocol": "omnisat.exec.v1",
        "first": {"type": "resize", "cols": 120, "rows": 40},
    }
    assert_restored(fake_termios, fake_tty, stdin.fileno())


@pytest.mark.parametrize("code", [0, 3, 127])
async def test_binary_relay_both_directions_and_exit_code(terminal, code):
    stdin, stdout, write_fd, fake_termios, fake_tty = terminal
    os.write(write_fd, b"ls\r")
    received: list[bytes] = []

    async def handler(websocket):
        await websocket.recv()
        await websocket.send(json.dumps({"type": "session", "id": "s-1"}))
        await websocket.send(json.dumps({"type": "banner", "text": "ignored"}))
        await websocket.send("not json")
        received.append(await websocket.recv())
        await websocket.send(b"file.txt\r\n")
        await websocket.send(json.dumps({"type": "exit", "code": code}))

    assert await run_against(handler, stdin, stdout) == code
    assert received == [b"ls\r"]
    assert stdout.buffer.getvalue() == b"file.txt\r\n"
    assert_restored(fake_termios, fake_tty, stdin.fileno())


async def test_resize_is_sent_on_sigwinch(terminal):
    stdin, stdout, *_ = terminal
    resizes: list[dict] = []

    async def handler(websocket):
        resizes.append(json.loads(await websocket.recv()))
        os.kill(os.getpid(), signal.SIGWINCH)
        resizes.append(json.loads(await websocket.recv()))
        await websocket.send(json.dumps({"type": "exit", "code": 0}))

    assert await run_against(handler, stdin, stdout) == 0
    assert resizes == [{"type": "resize", "cols": 120, "rows": 40}] * 2


@pytest.mark.parametrize(
    ("code", "reason", "expected"),
    [
        (4000, "", "maximum session duration reached"),
        (4001, "executable not found", "could not be started: executable not found"),
        (4002, "", "pod stopped before the command exited"),
        (1001, "", "server is shutting down"),
        (1011, "", "internal server error"),
        (1012, "", "server is restarting"),
    ],
)
async def test_close_codes_report_reason_and_session_id(
    terminal, capsys, code, reason, expected
):
    stdin, stdout, _, fake_termios, fake_tty = terminal

    session_id = "example-session"

    async def handler(websocket):
        await websocket.recv()
        await websocket.send(json.dumps({"type": "session", "id": session_id}))
        await websocket.close(code, reason)

    assert await run_against(handler, stdin, stdout) == 1
    error = capsys.readouterr().err
    assert expected in error
    assert f"(session {session_id})" in error
    if code == 4000:
        partial = (
            Path(__file__).parents[2]
            / "docs/_partials/cli-output/_exec-session-ended.md"
        )
        assert f"\n{error.strip()}\n```" in partial.read_text()
    assert len(error.strip().splitlines()) == 1
    assert_restored(fake_termios, fake_tty, stdin.fileno())


@pytest.fixture
def slow_client_send(monkeypatch):
    original = ClientConnection.send

    async def send(self, message, *args, **kwargs):
        await asyncio.sleep(0.1)
        return await original(self, message, *args, **kwargs)

    monkeypatch.setattr(ClientConnection, "send", send)


async def test_exit_code_wins_when_server_closes_before_reading(
    terminal, capsys, slow_client_send
):
    stdin, stdout, _, fake_termios, fake_tty = terminal

    async def handler(websocket):
        await websocket.send(json.dumps({"type": "session", "id": "s-1"}))
        await websocket.send(b"done\r\n")
        await websocket.send(json.dumps({"type": "exit", "code": 5}))

    assert await run_against(handler, stdin, stdout) == 5
    assert stdout.buffer.getvalue() == b"done\r\n"
    assert capsys.readouterr().err == ""
    assert_restored(fake_termios, fake_tty, stdin.fileno())


async def test_close_reason_reported_when_server_closes_before_reading(
    terminal, capsys, slow_client_send
):
    stdin, stdout, _, fake_termios, fake_tty = terminal

    async def handler(websocket):
        await websocket.send(json.dumps({"type": "session", "id": "s-1"}))
        await websocket.close(4001, "executable not found")

    assert await run_against(handler, stdin, stdout) == 1
    error = capsys.readouterr().err.strip().splitlines()
    assert error == [
        "Exec session ended: the command could not be started: "
        "executable not found (session s-1)"
    ]
    assert_restored(fake_termios, fake_tty, stdin.fileno())


async def test_unexpected_stdin_errors_surface(terminal, monkeypatch):
    stdin, stdout, write_fd, fake_termios, fake_tty = terminal
    os.write(write_fd, b"x")

    def broken_read(_fd, _size):
        raise OSError("stdin broken")

    monkeypatch.setattr(exec_session.os, "read", broken_read)

    async def handler(websocket):
        await websocket.wait_closed()

    with pytest.raises(OSError, match="stdin broken"):
        await run_against(handler, stdin, stdout)
    assert_restored(fake_termios, fake_tty, stdin.fileno())


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (
            429,
            json.dumps({"detail": "Tenant session limit reached"}),
            "Exec rejected: HTTP 429: Tenant session limit reached",
        ),
        (403, "", "Exec rejected: HTTP 403: not allowed (the tenant lacks"),
        (418, "", "Exec rejected: HTTP 418\n"),
    ],
)
async def test_rejected_handshake_prints_status_and_detail(
    terminal, capsys, status, body, expected
):
    stdin, stdout, _, fake_termios, fake_tty = terminal

    def reject(connection, _request):
        return connection.respond(status, body)

    async def handler(_websocket):
        pytest.fail("the handshake must be rejected")

    assert await run_against(handler, stdin, stdout, process_request=reject) == 1
    assert capsys.readouterr().err.startswith(expected)
    assert fake_tty.raw == []
    assert fake_termios.restored == []


async def test_terminal_is_restored_when_the_relay_fails(terminal):
    stdin, stdout, _, fake_termios, fake_tty = terminal

    class BrokenBuffer:
        def write(self, _data: bytes) -> None:
            raise OSError("stdout closed")

    stdout.buffer = BrokenBuffer()

    async def handler(websocket):
        await websocket.recv()
        await websocket.send(b"output")
        await websocket.wait_closed()

    with pytest.raises(OSError, match="stdout closed"):
        await run_against(handler, stdin, stdout)
    assert_restored(fake_termios, fake_tty, stdin.fileno())


async def test_exec_refuses_without_a_terminal(terminal):
    stdin, stdout, *_ = terminal
    with pytest.raises(RuntimeError, match="interactive terminal"):
        await exec_session.run_exec(
            "ws://127.0.0.1:1/unused",
            access_token="token",
            ssl_context=ssl.create_default_context(),
            stdin=FakeTerminal(stdin.fileno(), tty=False),
            stdout=stdout,
        )


async def test_exec_refuses_a_non_terminal_before_authenticating(monkeypatch):
    monkeypatch.setattr(command_line.sys, "stdin", io.StringIO())
    monkeypatch.setattr(
        command_line,
        "_session",
        lambda *_, **__: pytest.fail("authentication must not start"),
    )
    with pytest.raises(RuntimeError, match="interactive terminal"):
        await command_line._run(
            SimpleNamespace(username="alice", tenant="tenant-a", command="exec")
        )


def test_exec_is_refused_without_termios(monkeypatch):
    monkeypatch.setattr(exec_session, "termios", None)
    with pytest.raises(RuntimeError, match="use WSL"):
        exec_session.require_terminal(FakeTerminal(0), FakeTerminal(1))


def test_run_exec_command_grammar():
    parser = command_line._command_parser()
    args = parser.parse_args(
        ["r", "exec", "run-1", "--component", "main", "--", "sh", "-c", "echo --x"]
    )
    assert (args.command, args.run_id, args.component, args.exec_command) == (
        "exec",
        "run-1",
        "main",
        ["sh", "-c", "echo --x"],
    )
    assert parser.parse_args(["run", "exec", "run-1"]).exec_command == []
    top_level = command_line._parser().parse_args(
        ["run", "exec", "run-1", "--", "ls", "-la"]
    )
    assert top_level.exec_command == ["ls", "-la"]
    assert command_line._completion_candidates("run e", "e", set()) == ["exec", "e"]


async def test_interactive_shell_points_exec_to_the_terminal(monkeypatch):
    output = io.StringIO()
    monkeypatch.setattr(
        command_line, "console", command_line.Console(file=output, width=200)
    )
    commands = iter(("run exec run-1", "quit"))
    monkeypatch.setattr("builtins.input", lambda _: next(commands))
    monkeypatch.setattr(command_line.readline, "parse_and_bind", lambda _: None)
    monkeypatch.setattr(command_line.readline, "set_completer", lambda _: None)

    await command_line._prompt(object())

    assert "run exec must be run directly from a terminal" in output.getvalue()
