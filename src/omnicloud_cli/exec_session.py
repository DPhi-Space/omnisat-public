"""Interactive terminal session into a Workload Run component."""

import asyncio
import json
import os
import signal
import ssl
import sys
from typing import TextIO
from urllib.parse import quote, urlencode, urlsplit, urlunsplit

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidStatus

try:
    import termios
    import tty
except ImportError:
    termios = None  # type: ignore[assignment]
    tty = None  # type: ignore[assignment]

SUBPROTOCOL = "omnisat.exec.v1"
_MAX_STDIN_FRAME = 64 * 1024
_MAX_TERMINAL_SIZE = 1000
_CLOSE_REASONS = {
    1001: "the server is shutting down",
    1011: "internal server error",
    1012: "the server is restarting",
    4000: "maximum session duration reached",
    4001: "the command could not be started",
    4002: "the pod stopped before the command exited",
}

# The gateway drops the body of a rejected handshake, so the detail may be missing.
_REJECTION_HINTS = {
    400: "invalid request (e.g. --component is required for a multi-component "
    "run, or the command is invalid)",
    401: "authentication failed",
    403: "not allowed (the tenant lacks the exec capability, or these "
    "credentials are not allowed to open a shell)",
    404: "run or component not found",
    409: "tenant not ready, or no running pod for the component",
    429: "too many concurrent shell sessions",
    503: "exec temporarily unavailable",
}


def exec_url(
    controller_url: str,
    run_id: str,
    *,
    component: str | None = None,
    command: list[str] | None = None,
) -> str:
    parsed = urlsplit(controller_url.rstrip("/"))
    schemes = {"https": "wss", "http": "ws"}
    if parsed.scheme not in schemes:
        raise ValueError(f"Unsupported controller URL scheme: {parsed.scheme!r}")
    path = f"{parsed.path}/api/v1/workloads/runs/{quote(run_id, safe='')}/exec"
    query = [("componentName", component)] if component else []
    query += [("command", item) for item in command or []]
    return urlunsplit(
        (schemes[parsed.scheme], parsed.netloc, path, urlencode(query), "")
    )


def require_terminal(stdin: TextIO, stdout: TextIO) -> None:
    if termios is None:
        raise RuntimeError("run exec is not supported on Windows; use WSL.")
    if not (stdin.isatty() and stdout.isatty()):
        raise RuntimeError(
            "run exec requires an interactive terminal on both stdin and stdout."
        )


async def run_exec(
    url: str,
    *,
    access_token: str,
    ssl_context: ssl.SSLContext,
    stdin: TextIO = sys.stdin,
    stdout: TextIO = sys.stdout,
) -> int:
    """Relay the local terminal to the remote command and return its exit code."""
    require_terminal(stdin, stdout)
    try:
        websocket = await connect(
            url,
            additional_headers={"Authorization": f"Bearer {access_token}"},
            subprotocols=[SUBPROTOCOL],  # type: ignore[list-item]
            ssl=ssl_context if url.startswith("wss:") else None,
        )
    except InvalidStatus as error:
        status = error.response.status_code
        detail = _detail(status, error.response.body)
        print(
            f"Exec rejected: HTTP {status}" + (f": {detail}" if detail else ""),
            file=sys.stderr,
        )
        return 1
    except (OSError, TimeoutError, InvalidHandshake) as error:
        raise RuntimeError(f"Could not open exec session: {error}") from error

    assert termios is not None and tty is not None
    fd = stdin.fileno()
    loop = asyncio.get_running_loop()
    terminated = asyncio.Event()
    async with websocket:
        saved_attributes = termios.tcgetattr(fd)
        for signum in (signal.SIGTERM, signal.SIGHUP):
            loop.add_signal_handler(signum, terminated.set)
        try:
            tty.setraw(fd)
            exit_code, message = await _relay(websocket, fd, stdout, terminated)
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, saved_attributes)
            for signum in (signal.SIGTERM, signal.SIGHUP):
                loop.remove_signal_handler(signum)
    if message is not None:
        print(message, file=sys.stderr)
    return exit_code


def _detail(status: int, body: bytes | bytearray | None) -> str | None:
    text = (body or b"").decode(errors="replace").strip()
    if not text:
        return _REJECTION_HINTS.get(status)
    try:
        payload = json.loads(text)
    except ValueError:
        return text
    detail = payload.get("detail") if isinstance(payload, dict) else None
    return detail if isinstance(detail, str) else text


async def _relay(
    websocket: ClientConnection, fd: int, stdout: TextIO, terminated: asyncio.Event
) -> tuple[int, str | None]:
    loop = asyncio.get_running_loop()
    resized = asyncio.Event()
    session: dict[str, str] = {}
    # A failed send means the server closed; the receiver still drains any
    # buffered frames (including an exit frame) before reporting the close.
    tasks = set()
    if await _send_resize(websocket, stdout):
        tasks |= {
            asyncio.create_task(_pump_stdin(websocket, fd)),
            asyncio.create_task(_pump_resize(websocket, stdout, resized)),
        }
    receiver = asyncio.create_task(_receive(websocket, stdout, session))
    stopper = asyncio.create_task(terminated.wait())
    tasks |= {receiver, stopper}
    loop.add_signal_handler(signal.SIGWINCH, resized.set)
    try:
        pending = set(tasks)
        while True:
            done, pending = await asyncio.wait(
                pending, return_when=asyncio.FIRST_COMPLETED
            )
            for task in done:
                task.result()
            if receiver in done:
                return receiver.result()
            if stopper in done:
                return 1, _with_session("Exec session terminated by signal", session)
    finally:
        loop.remove_signal_handler(signal.SIGWINCH)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def _receive(
    websocket: ClientConnection, stdout: TextIO, session: dict[str, str]
) -> tuple[int, str | None]:
    while True:
        try:
            message = await websocket.recv()
        except ConnectionClosed:
            break
        if isinstance(message, bytes):
            stdout.buffer.write(message)
            stdout.buffer.flush()
            continue
        try:
            frame = json.loads(message)
        except ValueError:
            continue
        if not isinstance(frame, dict):
            continue
        if frame.get("type") == "session" and isinstance(frame.get("id"), str):
            session["id"] = frame["id"]
        elif frame.get("type") == "exit" and isinstance(frame.get("code"), int):
            return frame["code"], None
    code = websocket.close_code
    reason = _CLOSE_REASONS.get(code) if code is not None else None
    if reason is None:
        reason = f"connection closed (code {code})"
    if code == 4001 and websocket.close_reason:
        reason = f"{reason}: {websocket.close_reason}"
    return 1, _with_session(f"Exec session ended: {reason}", session)


def _with_session(message: str, session: dict[str, str]) -> str:
    if "id" in session:
        return f"{message} (session {session['id']})"
    return message


async def _pump_stdin(websocket: ClientConnection, fd: int) -> None:
    loop = asyncio.get_running_loop()
    while True:
        readable = loop.create_future()
        loop.add_reader(fd, lambda: readable.done() or readable.set_result(None))
        try:
            await readable
        finally:
            loop.remove_reader(fd)
        data = os.read(fd, _MAX_STDIN_FRAME)
        if not data or not await _send(websocket, data):
            return


async def _pump_resize(
    websocket: ClientConnection, stdout: TextIO, resized: asyncio.Event
) -> None:
    while True:
        await resized.wait()
        resized.clear()
        if not await _send_resize(websocket, stdout):
            return


async def _send(websocket: ClientConnection, message: str | bytes) -> bool:
    try:
        await websocket.send(message)
    except ConnectionClosed:
        return False
    return True


async def _send_resize(websocket: ClientConnection, stdout: TextIO) -> bool:
    size = os.get_terminal_size(stdout.fileno())
    return await _send(
        websocket,
        json.dumps(
            {
                "type": "resize",
                "cols": max(1, min(size.columns, _MAX_TERMINAL_SIZE)),
                "rows": max(1, min(size.lines, _MAX_TERMINAL_SIZE)),
            }
        ),
    )
