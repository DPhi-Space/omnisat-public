"""Check the actual terminal screen, not prompt-toolkit's cached render model."""

import codecs
import errno
import os
import select
import subprocess
import sys
import time
from pathlib import Path

import pyte
import pytest

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="requires a POSIX PTY")

CHILD = """
import asyncio, os
from contextlib import asynccontextmanager, nullcontext
from types import SimpleNamespace as NS
import httpx
from omnicloud_cli import command_line as cli
from omnicloud_cli.customer_controller import CustomerControllerClient
from omnicloud_cli.workspace import Workspace
from omnicloud_cli.simulation_clock import SimulationClock
from omnicloud_cli.pass_predictions import PassPredictions

async def idle(self):
    await asyncio.Event().wait()
SimulationClock.run = idle
PassPredictions.run = idle

class Stream(httpx.AsyncByteStream):
    def __init__(self, data):
        self.data = data
    async def __aiter__(self):
        await asyncio.sleep(.4)
        yield self.data

@asynccontextmanager
async def session(*a, **kw):
    def handler(request):
        name = request.url.path.rsplit("/", 1)[-1]
        if name == "missing":
            return httpx.Response(404, content=b'{"detail":"File not found"}')
        size = int(name)
        return httpx.Response(200, stream=Stream(b"x" * size), headers={"Content-Length": str(size)})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        yield CustomerControllerClient(http, access_token="test", downlink_base_url="https://files.example"), None

cli._session = session
cli._cached_ids = lambda *a: []

async def main():
    view = Workspace(NS(layout=os.environ["TEST_LAYOUT"], username="test", tenant="test", error_policy="fail"),
        NS(mode="real", connection="connected", invalidate=lambda: None), NS(operation=lambda context: nullcontext()),
        {"password": "test"})
    task = asyncio.create_task(view.run())
    while not (view.app and view.app.is_running and view.app.renderer._last_screen):
        await asyncio.sleep(.01)
    signals = int(os.environ["TEST_SIGNALS"])
    os.write(signals, b"R")
    active, completed = None, 0
    while not task.done():
        record = view.queue.active
        if record and record.transfer and record.id != active:
            active = record.id
            os.write(signals, b"A")
        finished = sum(r.state in {"completed", "failed"} for r in view.queue.records)
        if finished > completed:
            completed = finished
            os.write(signals, b"C")
        await asyncio.sleep(.01)
    await task

asyncio.run(main())
"""


class Terminal:
    def __init__(self, layout, monkeypatch, *, child=CHILD):
        import pty
        import termios

        self.master, slave = pty.openpty()
        termios.tcsetwinsize(slave, (18, 80))
        self.signal_reader, signal_writer = os.pipe()
        self.signals = b""
        self.raw = bytearray()
        self.screen = pyte.Screen(80, 18)
        self.stream = pyte.Stream(self.screen)
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        monkeypatch.delenv("PROMPT_TOOLKIT_NO_CPR", raising=False)
        env = dict(
            os.environ,
            TERM="xterm-256color",
            TEST_LAYOUT=layout,
            TEST_SIGNALS=str(signal_writer),
        )
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
        self.process = subprocess.Popen(
            [sys.executable, "-u", "-c", child],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            env=env,
            pass_fds=(signal_writer,),
        )
        os.close(slave)
        os.close(signal_writer)

    def read(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            for fd in select.select([self.master, self.signal_reader], [], [], 0.02)[0]:
                try:
                    data = os.read(fd, 65536)
                except OSError as error:
                    if error.errno != errno.EIO:
                        raise
                    data = b""
                if fd == self.signal_reader:
                    self.signals += data
                else:
                    self.raw.extend(data)
                    self.stream.feed(self.decoder.decode(data))
                    if b"\x1b[6n" in data:
                        self.send(
                            f"\x1b[{self.screen.cursor.y + 1};{self.screen.cursor.x + 1}R"
                        )
            assert self.process.poll() is None, "\n".join(self.screen.display)

    def until(self, predicate):
        end = time.monotonic() + 10
        while not predicate() and time.monotonic() < end:
            self.read(0.05)
        assert predicate(), "\n".join(self.screen.display)

    def send(self, text):
        os.write(self.master, text.encode())

    def close(self):
        self.process.terminate()
        self.process.wait(timeout=3)
        os.close(self.master)
        os.close(self.signal_reader)


def test_prediction_line_preserves_prompt_and_transfer_progress(tmp_path, monkeypatch):
    import termios

    predictions = """
import time
from omnicloud_cli.pass_predictions import PassPredictions
async def forecasts(self):
    while True:
        window = dict(station="Lausanne", start="2026-11-11T14:32:00Z", end="2026-11-11T14:39:00Z")
        self.value = dict(status="current", simulation_time="2026-11-11T14:00:00Z",
            horizon_end="2026-11-12T14:00:00Z", bands=dict(sband=window, xband=window))
        self.received = time.monotonic()
        self.queue.invalidate()
        await asyncio.sleep(.1)
PassPredictions.run = forecasts
"""
    child = CHILD.replace(
        "cli._session = session", predictions + "\ncli._session = session"
    )
    terminal = Terminal("right", monkeypatch, child=child)
    try:
        terminal.until(lambda: b"R" in terminal.signals)
        terminal.send(f"storage downlink pvc 40001 {tmp_path / 'out'}\r")
        terminal.until(lambda: b"A" in terminal.signals)
        terminal.send("partial")
        terminal.until(
            lambda: any(
                "SBand ○" in line and "11-11 14:32" in line
                for line in terminal.screen.display
            )
        )
        terminal.until(lambda: "XBand ○" in "\n".join(terminal.screen.display))
        terminal.until(lambda: b"C" in terminal.signals)
        terminal.until(
            lambda: "dphi> partial" in terminal.screen.display[terminal.screen.cursor.y]
        )
        termios.tcsetwinsize(terminal.master, (24, 160))
        terminal.screen.resize(lines=24, columns=160)
        terminal.until(lambda: "Lausanne" in "\n".join(terminal.screen.display))
        assert "dphi> partial" in terminal.screen.display[terminal.screen.cursor.y]
        assert (tmp_path / "out").stat().st_size == 40001
    finally:
        terminal.close()


def test_simulated_upload_progress_typing_resize_and_confirmation(
    tmp_path, monkeypatch
):
    import termios

    upload = """
from omnicloud_cli.transfer_progress import TransferProgress
async def simulate_upload(client, args, **kwargs):
    progress = kwargs["transfer_progress"]
    for phase, earned in [("queued", 0), ("waiting_channel", 0), ("simulating", 50),
                          ("simulating", 100), ("sending", 25), ("confirming", 100)]:
        progress(TransferProgress("uplink", earned, 100, phase, 2))
        await asyncio.sleep(.4)
    progress(TransferProgress("uplink", 100, 100, "complete"))
    return {"bytes":100}
cli._execute = simulate_upload
"""
    child = CHILD.replace("cli._session = session", upload + "\ncli._session = session")
    source = tmp_path / "source"
    source.write_bytes(b"x" * 100)
    terminal = Terminal("right", monkeypatch, child=child)
    try:
        terminal.until(lambda: b"R" in terminal.signals)
        terminal.send(f"storage uplink pvc {source} file\r")
        terminal.until(lambda: "queue #2" in "\n".join(terminal.screen.display))
        terminal.send("partial")
        terminal.until(lambda: "sim 50%" in "\n".join(terminal.screen.display))
        terminal.until(lambda: "sim 100%" in "\n".join(terminal.screen.display))
        termios.tcsetwinsize(terminal.master, (24, 65))
        terminal.screen.resize(lines=24, columns=65)
        terminal.until(lambda: "confirm" in "\n".join(terminal.screen.display))
        terminal.until(lambda: b"C" in terminal.signals)
        terminal.until(
            lambda: "dphi> partial" in terminal.screen.display[terminal.screen.cursor.y]
        )

    finally:
        terminal.close()


@pytest.mark.parametrize("layout", ["right"])
def test_active_prompt_survives_downloads_and_background_output(
    tmp_path, monkeypatch, layout
):
    terminal = Terminal(layout, monkeypatch)
    try:
        terminal.until(lambda: b"R" in terminal.signals)
        # Allow the stdout proxy to finish printing the startup message.
        terminal.read(0.3)
        for index, size in enumerate((0, 10, 40001)):
            destination = tmp_path / f"file{index}"
            terminal.send(f"storage downlink pvc {size} {destination}\r")
            terminal.until(lambda: terminal.signals.count(b"A") == index + 1)
            if index == 2:
                terminal.send("partial")
            terminal.until(lambda: terminal.signals.count(b"C") == index + 1)
            terminal.read(0.5)
            # Inspect the live cursor row: a prompt on a submitted command is insufficient.
            active_line = terminal.screen.display[terminal.screen.cursor.y]
            assert "dphi>" in active_line, "\n".join(terminal.screen.display)
            if index == 2:
                assert "dphi> partial" in active_line
            assert destination.read_bytes() == b"x" * size
        # Clear partially typed input, then exercise the error/result path too.
        terminal.send(f"\x15storage downlink pvc missing {tmp_path / 'missing'}\r")
        terminal.until(lambda: terminal.signals.count(b"C") == 4)
        terminal.read(0.5)
        assert "dphi>" in terminal.screen.display[terminal.screen.cursor.y]
        assert not (tmp_path / "missing").exists()
    finally:
        terminal.close()


@pytest.mark.parametrize("columns", [80, 180])
def test_prompt_survives_rendered_long_path_and_validation_error(monkeypatch, columns):
    import termios

    terminal = Terminal("right", monkeypatch)
    try:
        termios.tcsetwinsize(terminal.master, (24, columns))
        terminal.screen.resize(lines=24, columns=columns)
        terminal.until(lambda: b"R" in terminal.signals)
        terminal.send("wl create cuda-burst /nonexistent/cuda-burst.yaml")
        terminal.until(lambda: "yaml" in "\n".join(terminal.screen.display))
        terminal.send("\r")
        terminal.until(lambda: "[Errno 2]" in "\n".join(terminal.screen.display))
        terminal.send("sls")
        terminal.until(
            lambda: "dphi> sls" in terminal.screen.display[terminal.screen.cursor.y]
        )
        terminal.send("\r")
        terminal.until(lambda: "usage:" in "\n".join(terminal.screen.display))
        terminal.send("next")
        terminal.until(
            lambda: "dphi> next" in terminal.screen.display[terminal.screen.cursor.y]
        )
    finally:
        terminal.close()


ORBIT_CHILD = r"""
import asyncio, os
from types import SimpleNamespace as NS
from omnicloud_cli import command_line as cli
from omnicloud_cli.orbit import OrbitClient
from omnicloud_cli.workspace import Workspace

calls = 0
async def authenticate(*args):
    pass
async def snapshot(*args):
    global calls
    calls += 1
    if calls == 4 and os.environ.get('ORBIT_FINISH') == 'error':
        raise RuntimeError('test orbital feed failure')
    run, frame = ('run-1', 'TEME') if calls < 3 else ('run-2', 'J2000')
    return dict(status='stale' if calls == 2 else 'current', age_seconds=0,
        observation=dict(run_id=run, simulation_time='2026-11-09T12:00:00Z',
        frame=frame, position_km=dict(x=1,y=2,z=3), velocity_km_s=dict(x=4,y=5,z=6),
        latitude_deg=46, longitude_deg=6, altitude_km=550))
cli.PublicLogin.authenticate = authenticate
OrbitClient.snapshot = snapshot
cli._cached_ids = lambda *args: []

async def main():
    view = Workspace(NS(layout='right', username='test', tenant='test',
        gsm_url='https://gsm.test', error_policy='fail'),
        NS(mode='real', connection='disconnected', invalidate=lambda: None),
        NS(begin_command=lambda **kwargs: None), {'password':'test'})
    task = asyncio.create_task(view.run())
    while not (view.app and view.app.is_running and view.app.renderer._last_screen):
        await asyncio.sleep(.01)
    os.write(int(os.environ['TEST_SIGNALS']), b'R')
    while not task.done():
        # Exercise status invalidations while the fullscreen renderer is suspended.
        view.queue.notify()
        await asyncio.sleep(.05)
    await task
asyncio.run(main())
"""


@pytest.mark.parametrize("finish", ["cancel", "error"])
def test_orbital_watch_suspends_workspace_once_and_restores_it(monkeypatch, finish):
    import signal

    monkeypatch.setenv("ORBIT_FINISH", finish)
    terminal = Terminal("right", monkeypatch, child=ORBIT_CHILD)
    enter, leave = b"\x1b[?1049h", b"\x1b[?1049l"
    try:
        terminal.until(lambda: b"R" in terminal.signals)
        terminal.read(0.2)
        initial_enter, initial_leave = (
            terminal.raw.count(enter),
            terminal.raw.count(leave),
        )
        terminal.send("telemetry orbit --watch\r")
        # Wait for the rendered frame, since receiving a sample precedes the redraw.
        terminal.until(lambda: "TEME" in "\n".join(terminal.screen.display))
        terminal.until(lambda: "STALE" in "\n".join(terminal.screen.display))
        terminal.until(lambda: "J2000" in "\n".join(terminal.screen.display))
        screen = "\n".join(terminal.screen.display)
        assert "run-2" in screen and "CURRENT" in screen
        assert "run-1" not in screen and "TEME" not in screen
        assert terminal.raw.count(enter) == initial_enter
        assert terminal.raw.count(leave) == initial_leave + 1
        if finish == "cancel":
            os.kill(terminal.process.pid, signal.SIGINT)
        terminal.until(lambda: terminal.raw.count(enter) == initial_enter + 1)
        terminal.read(0.2)
        assert terminal.raw.count(enter) == initial_enter + 1
        assert terminal.raw.count(leave) == initial_leave + 1
        assert b"lost sys.stderr" not in terminal.raw
        assert b"TypeError" not in terminal.raw
        assert "dphi>" in "\n".join(terminal.screen.display)
    finally:
        terminal.close()


@pytest.mark.parametrize("pane", ["commands", "responses"])
def test_sgr_mouse_copy_on_release_and_mode_commands(monkeypatch, tmp_path, pane):
    monkeypatch.setenv("TEST_COPY_TARGET", str(tmp_path / "copied"))
    injection = """
from pathlib import Path
from omnicloud_cli import selection
async def mock_copy(text):
    Path(os.environ["TEST_COPY_TARGET"]).write_text(text)
selection.copy_text = mock_copy
"""
    child = CHILD.replace("async def main():", injection + "\nasync def main():")
    child = child.replace(
        "    task = asyncio.create_task(view.run())",
        '    view.execution_message("café 表\\nsecond")\n    task = asyncio.create_task(view.run())',
    )
    if pane == "commands":
        child = child.replace('view.execution_message("café', 'view.message("café')
    terminal = Terminal("right", monkeypatch, child=child)
    try:
        terminal.until(lambda: b"R" in terminal.signals)
        terminal.until(lambda: "café" in "\n".join(terminal.screen.display))
        y = next(i for i, line in enumerate(terminal.screen.display) if "café" in line)
        x = terminal.screen.display[y].index("café")
        terminal.send(f"\x1b[<0;{x + 1};{y + 1}M")
        terminal.send(f"\x1b[<32;80;{y + 2}M")
        terminal.read(0.15)
        assert not (tmp_path / "copied").exists()
        assert terminal.screen.buffer[y][x].reverse
        terminal.send(f"\x1b[<0;80;{y + 2}m")
        terminal.until(lambda: (tmp_path / "copied").exists())
        assert (tmp_path / "copied").read_text() == "café 表\nsecond"
        terminal.until(
            lambda: "REAL    Selection copied." in terminal.screen.display[-4]
        )
        terminal.send("mode dev\r")
        terminal.until(
            lambda: "Selected mode: DEV" in "\n".join(terminal.screen.display)
        )
        terminal.send("\x00")
        terminal.until(
            lambda: any(line.startswith("REAL") for line in terminal.screen.display)
        )
    finally:
        terminal.close()


def test_long_history_scroll_benchmark(monkeypatch, tmp_path):
    # Rendering and mouse navigation must remain proportional to the viewport.
    injection = """
from prompt_toolkit.formatted_text import FormattedText
from rich.text import Text
class CountedText(FormattedText):
    reads = 0
    def __iter__(self):
        self.reads += 1
        return super().__iter__()
"""
    child = CHILD.replace("async def main():", injection + "\nasync def main():")
    child = child.replace(
        "    task = asyncio.create_task(view.run())",
        """    view.append(lambda console: console.print(Text("\\n".join(f"history-{i:05d}" for i in range(20000)))))
    view.formatted_response = CountedText(view.formatted_response)
    task = asyncio.create_task(view.run())""",
    )
    child = child.replace(
        '    os.write(signals, b"R")',
        """    view.response_control._index_response()
    view.formatted_response.reads = 0
    os.write(signals, b"R")""",
    )
    child = child.replace(
        "        await asyncio.sleep(.01)\n    await task",
        """        if view.formatted_response.reads:
            os.write(signals, b"X")
        await asyncio.sleep(.01)
    await task""",
    )
    terminal = Terminal("right", monkeypatch, child=child)
    try:
        terminal.until(lambda: b"R" in terminal.signals)
        terminal.until(lambda: "history-19999" in "\n".join(terminal.screen.display))
        start = time.monotonic()
        terminal.send("\x1b[17~")  # F6 focuses responses.
        terminal.send("\x1b[H")
        terminal.until(lambda: "history-00000" in "\n".join(terminal.screen.display))
        terminal.send("\x1b[6~" * 20)
        terminal.until(lambda: "history-00220" in "\n".join(terminal.screen.display))
        elapsed = time.monotonic() - start
        assert elapsed < 3, f"Long-history navigation took {elapsed:.3f}s"
        assert b"X" not in terminal.signals, (
            "Scrolling rescanned the full response history"
        )
    finally:
        terminal.close()
