import asyncio
from contextlib import asynccontextmanager, nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from prompt_toolkit.data_structures import Size
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from rich.table import Table

from omnicloud_cli import command_line as cli
from omnicloud_cli.workspace import Workspace


async def eventually(predicate):
    async with asyncio.timeout(3):
        while not predicate():
            await asyncio.sleep(0.005)


class Terminal(DummyOutput):
    columns = 140
    rows = 30

    def __init__(self):
        self.text = []

    def get_size(self):
        return Size(rows=self.rows, columns=self.columns)

    def write(self, data):
        self.text.append(data)

    def write_raw(self, data):
        self.text.append(data)


async def test_predicted_visibility_second_line_typing_and_resize(make_workspace):
    import time

    terminal = Terminal()
    window = {
        "station": "Lausanne",
        "start": "2026-11-11T14:32:00Z",
        "end": "2026-11-11T14:39:00Z",
    }
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, terminal)
        view.queue.clients = (object(), object())
        view.queue.authentication = "authenticated"
        view.queue.predictions.value = {
            "status": "current",
            "simulation_time": "2026-11-11T14:00:00Z",
            "horizon_end": "2026-11-12T14:00:00Z",
            "bands": {"sband": window, "xband": window},
        }
        view.queue.predictions.received = time.monotonic()
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.app and view.app.is_running)
            await eventually(lambda: "Lausanne" in "".join(terminal.text))
            pipe.send_text("unfinished command")
            await eventually(
                lambda: view.app.current_buffer.text == "unfinished command"
            )
            terminal.columns = 80
            view.invalidate()
            await eventually(
                lambda: (
                    "SBand ○" in "".join(terminal.text)
                    and "11-11 14:32 -> 14:39" in "".join(terminal.text)
                )
            )
            assert view.app.current_buffer.text == "unfinished command"
            assert "GEO ISL" in "".join(terminal.text)
            terminal.columns = 30
            view.invalidate()
            await asyncio.sleep(0.1)
            assert view.queue.predictions.fragments(30)
            assert view.app.current_buffer.text == "unfinished command"
        finally:
            view.done = True
            if view.app and view.app.is_running:
                view.app.exit()
            await asyncio.wait_for(task, 3)


@pytest.fixture
def make_workspace(monkeypatch):
    monkeypatch.setenv("KEYCLOAK_PASSWORD", "startup-secret")
    monkeypatch.setattr(cli, "_cached_ids", lambda *args: [])
    monkeypatch.setattr(cli, "_remember_run_ids", lambda *args, **kwargs: None)
    monkeypatch.setattr(cli, "_remember_build_ids", lambda *args, **kwargs: None)

    @asynccontextmanager
    async def session(*args, **kwargs):
        yield object(), object()

    monkeypatch.setattr(cli, "_session", session)

    def factory(pipe, output, layout="right", mode="dev"):
        transport = Mock()
        transport.operation = lambda context: nullcontext()
        view = Workspace(
            SimpleNamespace(
                layout=layout, username="alice", tenant="team", error_policy="fail"
            ),
            SimpleNamespace(mode=mode, connection="connected", invalidate=lambda: None),
            transport,
            {},
            input=pipe,
            output=output,
        )

        async def idle():
            await asyncio.Event().wait()

        view.queue.clock.run = idle
        view.queue.predictions.run = idle
        return view

    return factory


@pytest.mark.parametrize("opened", [True, False])
@pytest.mark.parametrize(
    ("command", "spacecraft", "url"),
    [
        (
            "dashboard",
            "thor-devkit-stable",
            "https://ground.public.dphispace.com/grafana/",
        ),
        (
            "dashboard",
            "thor-devkit-01",
            "https://ground-devkit-01.public.dphispace.com/grafana/devkit-01/d/ground-overview/satellite-overview",
        ),
        ("docs", "thor-devkit-01", "https://omnisat.dphispace.com/docs"),
    ],
)
def test_browser_command_bypasses_paused_queue(
    make_workspace, monkeypatch, opened, command, spacecraft, url
):
    browser = Mock(return_value=opened)
    monkeypatch.setattr(cli.webbrowser, "open_new_tab", browser)
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, Terminal())
        view.queue.options.gsm_url = cli._SPACECRAFT_ENDPOINTS[spacecraft]
        view.queue.pause_reason = "user"

        view.handle(command)

        browser.assert_called_once_with(url)
        assert view.queue.records == []
        assert view.queue.pause_reason == "user"
        transcript = "\n".join(view.command_lines)
        assert ("Could not open a browser" in transcript) == (not opened)
        assert (url in transcript) == (not opened)


async def test_orbital_snapshot_bypasses_onboard_queue(make_workspace, monkeypatch):
    from test_orbit import snapshot

    calls = []

    async def orbital(options, command, **kwargs):
        calls.append(command)
        kwargs["render_snapshot"](snapshot())
        return 0

    monkeypatch.setattr(cli, "_run_orbit", orbital)
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, Terminal())
        view.queue.pause_reason = "user"
        view.handle("telemetry orbit")
        await view.orbit_task
        assert calls[0].command == "telemetry"
        assert view.queue.records == []
        assert view.queue.pause_reason == "user"
        view.response_text()
        assert "TEME" in view.ansi
        assert "Simulated orbital state" in view.ansi


async def test_foreground_orbital_watch_restores_workspace(make_workspace, monkeypatch):
    from omnicloud_cli import workspace

    suspended = []

    @asynccontextmanager
    async def terminal():
        suspended.append(True)
        try:
            yield
        finally:
            suspended.append(False)

    async def orbital(options, command, **kwargs):
        assert suspended == [True]
        assert command.watch
        return 0

    monkeypatch.setattr(workspace, "in_terminal", terminal)
    monkeypatch.setattr(cli, "_run_orbit", orbital)
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, Terminal())
        view.handle("telemetry orbit --watch")
        await view.orbit_task
        assert suspended == [True, False]
        assert view.orbit_task is None
        assert not view.queue.records
        assert "Orbital watch stopped" in "\n".join(view.command_lines)


@pytest.mark.parametrize("mode", ["dev", "real"])
async def test_async_results_typing_layout_resize_and_clear(
    make_workspace, monkeypatch, mode
):
    entered, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def execute(*args, **kwargs):
        calls.append(args)
        entered.set()
        await release.wait()
        kwargs["progress"]("progress message")
        return {"items": []}

    monkeypatch.setattr(cli, "_execute", execute)
    terminal = Terminal()
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, terminal, mode=mode)
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.app and view.app.is_running)
            pipe.send_text("storage list\n")
            await entered.wait()
            pipe.send_text("partially typed")
            await eventually(lambda: view.input.text == "partially typed")
            pipe.send_bytes(b"\x00")
            await asyncio.sleep(0.08)
            assert view.status.mode != mode
            assert view.queue.active.mode == mode
            release.set()
            await eventually(lambda: view.queue.records[0].state == "completed")
            assert view.input.text == "partially typed"
            assert len(calls) == 1
            view.set_layout("right")
            terminal.columns = 90
            view.invalidate()
            terminal.columns = 140
            terminal.columns, terminal.rows = 40, 8
            view.invalidate()
            await asyncio.sleep(0.08)
            assert not task.done()
            terminal.columns, terminal.rows = 140, 30
            view.handle("clear")
            assert view.entries and not view.command_lines
            assert len(view.queue.records) == 1
            view.handle("quit")
            await asyncio.wait_for(task, 2)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_response_follow_reflow_and_local_errors(make_workspace):
    terminal = Terminal()
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, terminal)
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.app and view.app.is_running)
            view.execution_message("\n".join(f"line {i}" for i in range(100)))
            view.response_text()
            pipe.send_bytes(b"\x1b[17~")
            await eventually(lambda: view.app.layout.has_focus(view.response_control))
            pipe.send_bytes(b"\x1b[1;5H")
            await eventually(lambda: not view.follow)
            assert view.position() == 0
            pipe.send_bytes(b"\x1b[1;5F")
            await eventually(lambda: view.follow)
            pipe.send_bytes(b"\x1b")
            await eventually(lambda: view.app.layout.has_focus(view.input))
            view.scroll(-20)
            old = view.position()
            view.execution_message("new result")
            view.response_text()
            assert view.position() == old and not view.follow
            view.scroll(1000)
            assert view.follow
            table = Table("Name", "Description")
            table.add_row("large result", "long response text " * 30)
            view.append(lambda console: console.print(table))
            view.response_text()
            wide = view.ansi
            terminal.columns = 90
            view.invalidate()
            await asyncio.sleep(0.08)
            view.response_text()
            assert view.ansi != wide
            view.handle("unknown-command")
            view.response_text()
            assert "invalid choice" in view.commands.text
            assert "invalid choice" not in view.ansi
            view.handle("help")
            view.response_text()
            assert view.help_visible
            assert "Ctrl-Space" in view.help.text
            assert "Ctrl-Space" not in view.commands.text
            assert "Ctrl-Space" not in view.ansi
            view.handle("quit")
            await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_mode_switch_preserves_input_pending_queue_and_quarter_split(
    make_workspace,
):
    terminal = Terminal()
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, terminal, mode="real")
        view.status.connection = "disconnected"
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.app and view.app.renderer._last_screen)
            view.handle("queue pause")
            pipe.send_text("storage list\n")
            await eventually(lambda: len(view.queue.records) == 1)
            record = view.queue.records[0]
            pipe.send_text("unfinished")
            await eventually(lambda: view.input.text == "unfinished")
            pipe.send_bytes(b"\x00")
            await eventually(lambda: view.status.mode == "dev")
            assert view.queue.options.mode == "dev"
            assert view.queue.session_options["mode"] == "dev"
            assert view.queue.options.mode == "dev"
            assert record.state == "pending" and view.queue.records == [record]
            assert view.input.text == "unfinished"
            await asyncio.sleep(0.08)
            position = (
                view.app.renderer._last_screen.visible_windows_to_write_positions[
                    view.responses
                ]
            )
            assert abs(position.xpos - terminal.columns / 4) <= 3
            pipe.send_bytes(b"\x00")
            await eventually(lambda: view.status.mode == "real")
            assert view.queue.options.mode == "real"
            assert view.input.text == "unfinished"
            for layout in ("auto", "bottom", "inline"):
                with pytest.raises(ValueError, match="Only layout right"):
                    view.set_layout(layout)
            view.handle("quit")
            await asyncio.wait_for(task, 2)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_shutdown_warning_prints_after_application_exits(
    make_workspace, monkeypatch
):
    entered = asyncio.Event()

    async def execute(*args, **kwargs):
        entered.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(cli, "_execute", execute)
    messages = []
    monkeypatch.setattr(
        cli.console.default, "print", lambda *args, **kwargs: messages.append(args)
    )
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, Terminal())
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.app and view.app.is_running)
            pipe.send_text("storage list\n")
            await entered.wait()
            view.queue.records[0].context.service_started = True
            view.handle("quit")
            await asyncio.wait_for(task, 2)
            assert not view.app.is_running
            assert view.queue.records[0].state == "unknown"
            assert any("inspect remote work" in str(message) for message in messages)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_masked_correction_keeps_input_and_history_private(make_workspace):
    terminal = Terminal()
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, terminal)
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.app and view.app.is_running)
            view.input.text = "s"
            view.input.buffer.start_completion()
            await eventually(lambda: view.input.buffer.complete_state is not None)
            view.handle("login")
            await eventually(lambda: view.login_future is not None)
            pipe.send_text("corrected-secret")
            await eventually(lambda: view.password.text == "corrected-secret")
            await asyncio.sleep(0.08)
            assert "corrected-secret" not in "".join(terminal.text)
            assert view.password.completer is None
            assert view.password.buffer.complete_state is None
            pipe.send_bytes(b"\x1bOP\x1f")
            await asyncio.sleep(0.08)
            assert not view.help_visible
            assert view.app.layout.has_focus(view.password)
            pipe.send_bytes(b"\x00")
            await eventually(lambda: view.status.mode == "real")
            assert view.password.text == "corrected-secret"
            screen = view.app.renderer._last_screen
            assert "storage (s)" not in "\n".join(
                "".join(cell.char for cell in row.values())
                for row in screen.data_buffer.values()
            )
            pipe.send_text("\n")
            await eventually(lambda: view.queue.password == "corrected-secret")
            assert view.input.text == "s"
            assert not list(view.password.buffer.history.get_strings())
            view.response_text()
            assert "corrected-secret" not in view.ansi + str(view.command_lines)
            assert view.queue.pause_reason == "credentials updated"
            view.handle("quit")
            await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


def input_row(view):
    screen = view.app.renderer._last_screen
    return screen.visible_windows_to_write_positions[view.input.window].ypos


@pytest.mark.parametrize("layout", ["right"])
async def test_top_down_transcript_and_bounded_completion(make_workspace, layout):
    terminal = Terminal()
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, terminal, layout=layout)
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.app and view.app.renderer._last_screen)
            first_row = input_row(view)
            assert first_row < 5
            view.message("first local line\nsecond local line")
            await eventually(lambda: input_row(view) == first_row + 2)
            view.handle("queue list")
            await eventually(lambda: input_row(view) == first_row + 4)
            assert not view.entries
            for _ in range(2):
                pipe.send_text("s")
                await eventually(lambda: view.input.buffer.complete_state is not None)
                await asyncio.sleep(0.08)
                screen = view.app.renderer._last_screen
                command_width = terminal.columns // 4
                menu_rows = [
                    (y, "".join(row[x].char for x in range(command_width)))
                    for y, row in screen.data_buffer.items()
                    if "storage (s)" in "".join(c.char for c in row.values())
                ]
                assert menu_rows
                response_y = screen.visible_windows_to_write_positions[
                    view.responses
                ].ypos
                if layout == "bottom":
                    assert all(y < response_y for y, _ in menu_rows)
                pipe.send_bytes(b"\x1b[B")
                await eventually(
                    lambda: view.input.buffer.complete_state.complete_index is not None
                )
                selected = view.input.buffer.complete_state.current_completion
                view.execution_message("asynchronous progress")
                await asyncio.sleep(0.08)
                assert view.input.buffer.complete_state.current_completion == selected
                pipe.send_bytes(b"\x1b")
                await eventually(lambda: view.input.buffer.complete_state is None)
                assert not view.queue.records
                pipe.send_bytes(b"\x03")
                await eventually(lambda: not view.input.text)
                view.message("\n".join(f"local {i}" for i in range(60)))
                await eventually(lambda: view.commands.window.vertical_scroll > 0)
                assert input_row(view) < terminal.rows - 2
                terminal.columns -= 10
                terminal.rows -= 2
                view.invalidate()
            pipe.send_text("wl")
            await eventually(lambda: view.input.buffer.complete_state is not None)
            pipe.send_bytes(b"\t")
            await eventually(lambda: view.input.text == "workload")
            view.handle("quit")
            await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize("layout", ["right"])
async def test_local_guidance_and_remote_failures_use_separate_panes(
    make_workspace, monkeypatch, layout
):
    entered, release = asyncio.Event(), asyncio.Event()

    async def execute(*args, **kwargs):
        entered.set()
        await release.wait()
        kwargs["progress"]("remote progress")
        raise RuntimeError("remote failure")

    monkeypatch.setattr(cli, "_execute", execute)
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, Terminal(), layout=layout)
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.app and view.app.is_running)
            view.handle("storage list")
            await entered.wait()
            for command in (
                "unknown-command",
                "storage",
                "storage uplink volume",
                "storage uplink volume /missing-local-smoke-file remote",
                "'",
                "help",
                "queue list",
                "layout nowhere",
                "login",
                "run exec run-1 -- echo hello",
            ):
                view.handle(command)
            local = view.commands.text
            assert "invalid choice" in local
            assert "required" in local
            assert "No such file" in local
            assert "not supported in the queue" in local
            assert "No closing quotation" in local
            assert view.help_visible
            assert "Ctrl-Space" in view.help.text
            assert "Ctrl-Space" not in local
            assert "#1 active" in local
            assert "Only layout right" in local
            assert "Wait for all active operations" in local
            view.response_text()
            assert not view.ansi
            release.set()
            await eventually(lambda: view.queue.records[0].state == "failed")
            view.response_text()
            assert "#1" in view.ansi
            assert "remote progress" in view.ansi and "remote failure" in view.ansi
            assert "remote progress" not in view.commands.text
            assert "remote failure" not in view.commands.text
            view.handle("quit")
            await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


def screen_text(view):
    return "\n".join(
        "".join(row[x].char for x in range(view.dimensions()[0]))
        for _, row in sorted(view.app.renderer._last_screen.data_buffer.items())
    )


@pytest.mark.parametrize("layout", ["right"])
@pytest.mark.parametrize("mode,color", [("dev", "00E5FF"), ("real", "FF4FD8")])
async def test_borders_help_overlay_focus_scrolling_and_resize(
    make_workspace, layout, mode, color
):
    from omnicloud_cli.status_display import TERMINAL_STYLE

    terminal = Terminal()
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, terminal, layout=layout, mode=mode)
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.app and view.app.renderer._last_screen)
            screen = view.app.renderer._last_screen
            assert screen.data_buffer[0][0].char == "┌"
            attrs = TERMINAL_STYLE.get_attrs_for_style_str(
                screen.data_buffer[0][0].style
            )
            assert attrs.color == color and attrs.bold
            content_style = screen.data_buffer[1][1].style
            assert TERMINAL_STYLE.get_attrs_for_style_str(content_style).color != color
            assert "Ctrl-Space" not in screen_text(view)
            assert "layout auto|right|bottom|inline" not in screen_text(view)
            view.input.text = "storage l"
            view.input.buffer.cursor_position = 3
            document = view.input.buffer.document
            history = list(view.input.buffer.history.get_strings())
            pipe.send_bytes(b"\x1bOP")  # F1
            await eventually(lambda: view.help_visible)
            assert view.app.layout.has_focus(view.help)
            assert "storage (s)" in view.help.text
            assert "Ctrl-L" in view.help.text
            assert not view.commands.window.right_margins
            assert not view.help.window.right_margins
            pipe.send_text("ignored while help is open")
            await asyncio.sleep(0.08)
            assert view.input.buffer.document == document
            assert "bright cyan" in view.help.text
            pipe.send_bytes(b"\x1b[F")  # End
            await eventually(lambda: view.help.buffer.document.cursor_position_row > 15)
            pipe.send_bytes(b"\x1b[H")  # Home
            await eventually(lambda: view.help.buffer.cursor_position == 0)
            pipe.send_bytes(b"\x1b[6~")  # PageDown
            await eventually(lambda: view.help.buffer.cursor_position > 0)
            view.execution_message("result while help is open")
            terminal.columns, terminal.rows = 72, 18
            view.invalidate()
            await asyncio.sleep(0.08)
            assert view.help_visible and view.app.layout.has_focus(view.help)
            assert view.input.buffer.document == document
            assert list(view.input.buffer.history.get_strings()) == history
            pipe.send_bytes(b"\x1f")  # Ctrl+/
            await eventually(lambda: not view.help_visible)
            assert view.app.layout.has_focus(view.input)
            assert view.input.buffer.document == document
            # Return to the response focus and scroll position that opened help.
            view.execution_message("\n".join(f"response {i}" for i in range(80)))
            view.scroll(-1000)
            view.app.layout.focus(view.response_control)
            saved_scroll = view.response_position
            pipe.send_bytes(b"\x1f")
            await eventually(lambda: view.help_visible)
            pipe.send_bytes(b"\x1b")
            await eventually(lambda: not view.help_visible)
            assert view.app.layout.has_focus(view.response_control)
            assert view.response_position == saved_scroll and not view.follow
            view.handle("help storage")
            assert view.help_visible and "uplink" in view.help.text
            assert "Status:" not in view.help.text
            view.close_help()
            view.handle("help nonexistent")
            assert not view.help_visible
            assert "invalid choice" in view.commands.text
            view.handle("quit")
            await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize("layout", ["right"])
@pytest.mark.parametrize("clear", ["ctrl-l", "clear", "c"])
async def test_command_only_clear_during_execution(
    make_workspace, monkeypatch, layout, clear
):
    entered, release = asyncio.Event(), asyncio.Event()

    async def execute(*args, **kwargs):
        entered.set()
        kwargs["progress"]("\n".join(f"remote {i}" for i in range(80)))
        await release.wait()
        return {"items": []}

    monkeypatch.setattr(cli, "_execute", execute)
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, Terminal(), layout=layout)
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.app and view.app.renderer._last_screen)
            pipe.send_text("storage list\n")
            await entered.wait()
            view.message("\n".join(f"local {i}" for i in range(50)))
            view.scroll(-1000)
            await eventually(lambda: view.commands.window.vertical_scroll > 0)
            view.input.text = "unfinished"
            before = (list(view.entries), view.response_position, view.follow)
            history = list(view.input.buffer.history.get_strings())
            if clear == "ctrl-l":
                pipe.send_bytes(b"\x0c")
            else:
                view.handle(clear)
            await eventually(lambda: not view.command_lines)
            await eventually(lambda: input_row(view) == 1)
            assert view.input.text == "unfinished"
            assert list(view.input.buffer.history.get_strings()) == history
            assert (view.entries, view.response_position, view.follow) == before
            assert view.queue.records[0].state == "active"
            view.show_help()
            release.set()
            await eventually(lambda: view.queue.records[0].state == "completed")
            assert view.help_visible and view.app.layout.has_focus(view.help)
            view.close_help()
            view.queue.pause_reason = "user"
            view.handle("storage list")
            assert view.queue.records[1].state == "pending"
            view.handle("queue clear")
            assert view.queue.records[1].state == "canceled"
            assert view.queue.records[0].state == "completed"
            view.handle("quit")
            await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize("layout", ["right"])
@pytest.mark.parametrize("mode", ["dev", "real"])
async def test_compact_idrs_status_updates_preserve_input(make_workspace, layout, mode):
    terminal = Terminal()
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, terminal, layout=layout, mode=mode)
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.app and view.app.renderer._last_screen)
            view.app.current_buffer.text = "partially typed"
            for state, icon in (
                ("connected", "●"),
                ("disconnected", "○"),
                ("unknown", "◌"),
                ("GSM unreachable", "◌"),
            ):
                view.status.connection = state
                view.status.invalidate()
                expected = f"GEO ISL  {icon} | ≡ 0 | ▶ —"
                await eventually(
                    lambda: (
                        " ".join(expected.split())
                        in " ".join(screen_text(view).split())
                    )
                )
                assert view.app.current_buffer.text == "partially typed"
                assert "GEO ISL  " + icon + " connected" not in screen_text(view)
                assert "disconnected" not in screen_text(view)
                assert "unknown" not in screen_text(view)
                assert "status unavailable" not in screen_text(view)
            pipe.send_bytes(b"\x03")
            pipe.send_text("quit\n")
            await asyncio.wait_for(task, 3)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize("layout", ["right"])
async def test_transfer_footer_survives_typing_resize_and_layout(
    make_workspace, monkeypatch, layout
):
    from omnicloud_cli.transfer_progress import TransferProgress

    release = asyncio.Event()

    async def execute(*args, **kwargs):
        callback = kwargs["transfer_progress"]
        for count in range(50):
            callback(TransferProgress("downlink", count, 100, "receiving"))
            await asyncio.sleep(0.01)
        await release.wait()
        callback(TransferProgress("uplink", 100, 100, "confirming"))
        await asyncio.sleep(0.3)
        return {"items": []}

    monkeypatch.setattr(cli, "_execute", execute)
    terminal = Terminal()
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, terminal, layout=layout)
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.app and view.app.is_running)
            pipe.send_text("storage list\n")
            await eventually(lambda: view.queue.active and view.queue.active.transfer)
            pipe.send_text("queue list\n")
            await asyncio.sleep(0.1)
            pipe.send_text("partial")
            await eventually(lambda: view.app.current_buffer.text == "partial")
            terminal.columns = 65
            view.invalidate()
            await asyncio.sleep(0.3)
            assert "↓DL" in "".join(terminal.text)
            assert view.app.current_buffer.text == "partial"
            pipe.send_bytes(b"\x00")
            await asyncio.sleep(0.08)
            assert view.status.mode == "real"
            assert view.queue.active.mode == "dev"
            await eventually(lambda: view.queue.active.transfer.transferred == 49)
            assert "DEV bg 1/0/0" in screen_text(view)
            assert "↓DL" not in screen_text(view)
            pipe.send_bytes(b"\x00")
            await eventually(lambda: view.status.mode == "dev")
            release.set()
            await eventually(lambda: "↑UL" in screen_text(view))
            await eventually(lambda: view.queue.records[0].state == "completed")
            assert view.queue.records[0].transfer is None
            assert view.app.current_buffer.text == "partial"
        finally:
            release.set()
            view.done = True
            if view.app and view.app.is_running:
                view.app.exit()
            await asyncio.wait_for(task, 3)


@pytest.mark.parametrize("layout", ["right"])
async def test_help_jk_navigation_and_input_isolation(make_workspace, layout):
    terminal = Terminal()
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, terminal, layout=layout)
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.app and view.app.renderer._last_screen)
            view.input.text = "preserved input"
            document = view.input.buffer.document
            view.show_help()
            await eventually(lambda: view.help.window.render_info)
            pipe.send_text("jjj")
            await eventually(lambda: view.help.buffer.document.cursor_position_row == 3)
            pipe.send_text("kk")
            await eventually(lambda: view.help.buffer.document.cursor_position_row == 1)
            pipe.send_text("kkkk")
            await eventually(lambda: view.help.buffer.cursor_position == 0)
            pipe.send_text("j" * 100)
            await eventually(
                lambda: (
                    view.help.buffer.document.cursor_position_row
                    == view.help.buffer.document.line_count - 1
                )
            )
            assert view.input.buffer.document == document
            terminal.columns, terminal.rows = 65, 16
            view.invalidate()
            await asyncio.sleep(0.1)
            assert "j/k" in view.help_hint()
            assert (
                view.help.buffer.document.cursor_position_row
                == view.help.buffer.document.line_count - 1
            )
            pipe.send_bytes(b"\x1b")
            await eventually(lambda: not view.help_visible)
            assert view.input.buffer.document == document
            view.show_help(["storage"])
            assert view.help.buffer.cursor_position == 0
            assert "uplink" in view.help.text
        finally:
            view.done = True
            if view.app and view.app.is_running:
                view.app.exit()
            await asyncio.wait_for(task, 3)


async def test_compact_startup_escape_and_response_cache(make_workspace):
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, Terminal())
        assert view.command_lines == []
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.app and view.app.is_running)
            view.handle("help")
            await eventually(lambda: view.help_visible)
            pipe.send_bytes(b"\x1b")
            async with asyncio.timeout(0.25):
                while view.help_visible:
                    await asyncio.sleep(0.005)
            assert view.app.layout.has_focus(view.input)
            view.execution_message("\n".join(str(i) for i in range(100)))
            rendered = view.response_text()
            view.scroll(-1)
            top = view.position()
            assert view.response_text() is rendered
            view.scroll(-1)
            assert view.position() == top - 1
            view.execution_message("new output")
            assert view.position() == top - 1
            view.handle("quit")
            await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


def test_large_history_formats_only_new_entries_and_rendering_is_read_only(
    make_workspace,
):
    from collections import Counter

    counts = Counter()
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, Terminal())
        for index in range(500):

            def render(console, index=index):
                counts[index] += 1
                console.print(f"response {index}\n" + "long contents " * 30)

            view.append(render)
        assert len(view.entries) == 500
        assert set(counts.values()) == {1}
        view.scroll(-400)
        before = view.position()
        for _ in range(20):
            view.scroll(-1)
            view.response_text()
            view.queue.formatted_label()
        assert view.position() == before - 20
        assert set(counts.values()) == {1}
        saved = view.position()
        view.execution_message("new result")
        assert view.position() == saved and not view.follow
        assert set(counts.values()) == {1}
        viewport = (view.response_position, view.follow, view.responses.vertical_scroll)
        for _ in range(10):
            view.position()
            view.response_text()
        assert (
            view.response_position,
            view.follow,
            view.responses.vertical_scroll,
        ) == viewport
        view.scroll(10**9)
        assert view.follow
        view.execution_message("last result")
        assert view.position() == view.line_count - view.response_height


def test_resize_preserves_viewed_block_and_clamps_viewport(make_workspace):
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, Terminal())
        for index in range(30):
            view.execution_message(f"block {index}: " + "long text " * 40)
        view.scroll(-(10**9))
        view.scroll(view.entry_starts[12] + 1)
        assert not view.follow
        view.reconcile_responses(width=35, height=10)
        assert view.entry_starts[12] <= view.position() < view.entry_starts[13]
        view.reconcile_responses(width=120, height=10000)
        assert view.position() == 0
        view.scroll(10**9)
        assert view.follow
        view.reconcile_responses(width=25, height=8)
        assert view.position() == view.line_count - 8


async def test_last_response_remains_visible_above_four_line_footer(make_workspace):
    terminal = Terminal()
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, terminal)
        for index in range(40):
            view.append(
                lambda console, index=index: console.print(f"result-{index:03d}")
            )

        def final_table(console):
            table = Table("Final result")
            table.add_row("last-table-row")
            console.print(table)

        view.append(final_table)
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.app and view.app.renderer._last_screen)
            for columns, rows in [(140, 30), (65, 18), (100, 40)]:
                terminal.columns, terminal.rows = columns, rows
                view.invalidate()
                await asyncio.sleep(0.1)
                assert "result-039" in screen_text(view)
                lines = screen_text(view).splitlines()
                assert "last-table-row" in lines[rows - 7]
                assert "└" in lines[rows - 6]  # Complete table bottom.
                assert "┘" in lines[rows - 5]  # Response pane border.
                assert lines[rows - 4].startswith("DEV")
                view.scroll(-10)
                assert not view.follow
                view.scroll(10**9)
                view.invalidate()
                await asyncio.sleep(0.1)
                assert "result-039" in screen_text(view)
        finally:
            view.done = True
            if view.app and view.app.is_running:
                view.app.exit()
            await asyncio.wait_for(task, 3)


def test_scroll_redraw_does_not_rescan_response_history(make_workspace):
    from prompt_toolkit.application.current import get_app
    from prompt_toolkit.formatted_text import FormattedText
    from rich.text import Text

    class CountedText(FormattedText):
        reads = 0

        def __iter__(self):
            self.reads += 1
            return super().__iter__()

    with create_pipe_input() as pipe:
        view = make_workspace(pipe, Terminal())
        view.append(lambda console: console.print(Text("response line\n" * 2000)))
        snapshot = CountedText(view.formatted_response)
        view.formatted_response = snapshot
        view.response_control.create_content(80, 20)
        snapshot.reads = 0
        for _ in range(20):
            get_app().render_counter += 1
            view.scroll(-1)
            view.response_control.preferred_width(80)
            content = view.response_control.create_content(80, 20)
            assert content.get_line(view.position())
        assert snapshot.reads == 0, "Scrolling rescans the complete response history"


def test_response_line_index_refreshes_on_append_and_resize(make_workspace):
    from rich.text import Text

    with create_pipe_input() as pipe:
        view = make_workspace(pipe, Terminal())
        view.append(lambda console: console.print(Text("first\nsecond")))
        before = view.response_control.create_content(80, 20)
        assert "first" in "".join(text for _, text in before.get_line(0))
        view.append(lambda console: console.print(Text("third long response " * 10)))
        appended = view.response_control.create_content(80, 20)
        assert appended.line_count > before.line_count
        view.reconcile_responses(width=20, height=10)
        resized = view.response_control.create_content(20, 10)
        assert resized.line_count > appended.line_count
        assert before.get_line(0) == appended.get_line(0)


@pytest.mark.parametrize("mode,label", [("dev", "DEV"), ("real", "REAL")])
def test_response_heading_uses_only_captured_mode(make_workspace, mode, label):
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, Terminal())
        view.status.mode = "real" if mode == "dev" else "dev"
        record = SimpleNamespace(
            id=18,
            mode=mode,
            queue_name="commands",
            args=SimpleNamespace(command="storage"),
            state="completed",
            result={"files": []},
        )
        view.result(record)
        assert f"#18 [{label}] storage response" in view.ansi
        assert f"[{mode} commands]" not in view.ansi


@pytest.mark.parametrize("pane", ["commands", "responses"])
async def test_selection_clamps_to_pane_freezes_only_origin_and_copies(
    make_workspace, monkeypatch, pane
):
    from prompt_toolkit.data_structures import Point
    from prompt_toolkit.mouse_events import MouseButton, MouseEvent, MouseEventType
    from rich.text import Text

    from omnicloud_cli import selection

    copied = []

    async def copy(text):
        copied.append(text)

    monkeypatch.setattr(selection, "copy_text", copy)
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, Terminal())
        view.message("command-only α\nsecond command")
        view.append(
            lambda console: console.print(
                Text("表 café é\n┌──┐\n│表│\n└──┘", style="bold red")
            )
        )
        task = asyncio.create_task(view.run())
        try:
            await eventually(
                lambda: view.responses.render_info and view.commands.window.render_info
            )
            left, top, width, height = view.selection.bounds(pane)

            def mouse(kind, x, y):
                event = MouseEvent(Point(x=x, y=y), kind, MouseButton.LEFT, frozenset())
                view.app.renderer.mouse_handlers.mouse_handlers[y][x](event)

            mouse(MouseEventType.MOUSE_DOWN, left, top)
            snapshot = (
                view.response_text() if pane == "responses" else view.commands.text
            )
            view.execution_message("new-response")
            view.message("new-command")
            assert (
                view.response_text() if pane == "responses" else view.commands.text
            ) == snapshot
            assert ("new-command" in view.commands.text) == (pane == "responses")
            assert ("new-response" in view.ansi) == (pane == "commands")
            # Release across the neighboring pane and footer: capture stays in origin.
            mouse(MouseEventType.MOUSE_MOVE, 139, 28)
            assert not copied
            assert any(
                "reverse" in span[0]
                for span in view.selection.highlight(
                    pane,
                    view.selection.start[0],
                    view.selection.lines[view.selection.start[0]],
                )
            )
            mouse(MouseEventType.MOUSE_UP, 139, 28)
            await eventually(lambda: copied)
            assert len(copied) == 1
            assert "\x1b" not in copied[0] and "startup-secret" not in copied[0]
            if pane == "responses":
                assert copied[0] == "表 café é\n┌──┐\n│表│\n└──┘\n"
                assert "command-only" not in copied[0]
            else:
                assert copied[0] == "command-only α\nsecond command"
                assert "表" not in copied[0]
            assert "new-response" in view.ansi and "new-command" in view.commands.text
            await eventually(lambda: view.selection.feedback == "Selection copied.")
            view.handle("quit")
            await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize("finish", ["click", "escape", "resize"])
async def test_selection_no_copy_on_click_cancel_or_resize(
    make_workspace, monkeypatch, finish
):
    from unittest.mock import AsyncMock

    from prompt_toolkit.data_structures import Point
    from prompt_toolkit.mouse_events import MouseButton, MouseEvent, MouseEventType

    from omnicloud_cli import selection

    copy = AsyncMock()
    monkeypatch.setattr(selection, "copy_text", copy)
    terminal = Terminal()
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, terminal)
        view.execution_message("select me\nsecond line")
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.responses.render_info)
            left, top, _, _ = view.selection.bounds("responses")

            def mouse(kind, x, y):
                view.app.renderer.mouse_handlers.mouse_handlers[y][x](
                    MouseEvent(Point(x=x, y=y), kind, MouseButton.LEFT, frozenset())
                )

            mouse(MouseEventType.MOUSE_DOWN, left, top)
            if finish == "click":
                await asyncio.sleep(0.15)  # Holding at the top edge is still a click.
                mouse(MouseEventType.MOUSE_UP, left, top)
            else:
                mouse(MouseEventType.MOUSE_MOVE, left + 5, top)
                if finish == "escape":
                    pipe.send_bytes(b"\x1b")
                else:
                    terminal.columns, terminal.rows = 100, 24
                    view.invalidate()
            await eventually(lambda: view.selection.pane is None)
            await asyncio.sleep(0.05)
            copy.assert_not_called()
            view.handle("quit")
            await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_selection_scroll_cache_live_operations_and_clipboard_failure(
    make_workspace, monkeypatch
):
    from prompt_toolkit.data_structures import Point
    from prompt_toolkit.formatted_text import FormattedText
    from prompt_toolkit.mouse_events import MouseButton, MouseEvent, MouseEventType

    from omnicloud_cli import selection

    started, release = asyncio.Event(), asyncio.Event()

    async def execute(*args, **kwargs):
        started.set()
        await release.wait()
        return {"items": []}

    async def failed_copy(text):
        raise ValueError(
            "Clipboard unavailable: install wl-clipboard or rerun guided setup."
        )

    monkeypatch.setattr(cli, "_execute", execute)
    monkeypatch.setattr(selection, "copy_text", failed_copy)

    class CountedText(FormattedText):
        reads = 0

        def __iter__(self):
            self.reads += 1
            return super().__iter__()

    with create_pipe_input() as pipe:
        view = make_workspace(pipe, Terminal())
        view.execution_message("\n".join(f"line {i}" for i in range(4000)))
        view.formatted_response = CountedText(view.formatted_response)
        view.scroll(-100000)
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.responses.render_info)
            view.handle("storage list")
            await started.wait()
            left, top, width, height = view.selection.bounds("responses")

            def mouse(kind, x, y):
                view.app.renderer.mouse_handlers.mouse_handlers[y][x](
                    MouseEvent(Point(x=x, y=y), kind, MouseButton.LEFT, frozenset())
                )

            mouse(MouseEventType.MOUSE_DOWN, left, top)
            snapshot = view.formatted_response
            snapshot.reads = 0
            mouse(MouseEventType.MOUSE_MOVE, left + 5, top + height - 1)
            await asyncio.sleep(0.25)
            assert 1 <= view.position() <= 3  # Auto-scroll is bounded to ten lines/s.
            mouse(MouseEventType.SCROLL_DOWN, left + 5, top + height - 1)
            await eventually(lambda: view.position() >= 4)
            assert snapshot.reads == 0
            release.set()
            await eventually(lambda: view.queue.records[0].state == "completed")
            assert view.formatted_response is snapshot
            assert "≡ 0" in view.queue.label()
            mouse(MouseEventType.MOUSE_UP, left + 5, top + height - 1)
            await eventually(lambda: "install wl-clipboard" in view.selection.feedback)
            assert view.formatted_response is not snapshot
            view.handle("quit")
            await task
        finally:
            release.set()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_password_field_cannot_start_selection(make_workspace, monkeypatch):
    from prompt_toolkit.data_structures import Point
    from prompt_toolkit.mouse_events import MouseButton, MouseEvent, MouseEventType

    with create_pipe_input() as pipe:
        view = make_workspace(pipe, Terminal())
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.app and view.app.is_running)
            view.handle("login")
            await eventually(lambda: view.password.window.render_info)
            view.password.text = "never-copy-password"
            info = view.password.window.render_info
            x, y = info._x_offset + 11, info._y_offset
            view.app.renderer.mouse_handlers.mouse_handlers[y][x](
                MouseEvent(
                    Point(x=x, y=y),
                    MouseEventType.MOUSE_DOWN,
                    MouseButton.LEFT,
                    frozenset(),
                )
            )
            assert view.selection.pane is None
            assert "never-copy-password" not in view.commands.text
            pipe.send_bytes(b"\x1b")
            await eventually(lambda: view.login_future is None)
            view.handle("quit")
            await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_mode_commands_preserve_active_and_pending_work(
    make_workspace, monkeypatch
):
    started, release = asyncio.Event(), asyncio.Event()

    async def execute(*args, **kwargs):
        started.set()
        await release.wait()
        return {"files": []}

    monkeypatch.setattr(cli, "_execute", execute)
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, Terminal())
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.app and view.app.is_running)
            view.handle("storage list")
            await started.wait()
            view.handle("storage list")
            captured = [(r.id, r.mode, r.state) for r in view.queue.records]
            view.handle("mode real")
            assert view.status.mode == "real"
            view.handle("mode")
            assert "Selected mode: REAL." in view.commands.text
            view.handle("mode typo")
            assert "Usage: mode" in view.commands.text
            assert [(r.id, r.mode, r.state) for r in view.queue.records] == captured
            pipe.send_bytes(b"\x00")
            await eventually(lambda: view.status.mode == "dev")
            view.handle("mode real")
            assert view.status.mode == "real"
            view.handle("mode dev")
            assert view.status.mode == "dev"
            assert [(r.id, r.mode, r.state) for r in view.queue.records] == captured
            view.handle("quit")
            await task
        finally:
            release.set()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize("start,end,expected", [(1, 3, "表"), (4, 1, "表é")])
async def test_unicode_cell_boundaries_and_reverse_selection(
    make_workspace, monkeypatch, start, end, expected
):
    from prompt_toolkit.data_structures import Point
    from prompt_toolkit.mouse_events import MouseButton, MouseEvent, MouseEventType
    from rich.text import Text

    from omnicloud_cli import selection

    copied = []

    async def copy(text):
        copied.append(text)

    monkeypatch.setattr(selection, "copy_text", copy)
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, Terminal())
        view.append(lambda console: console.print(Text("A表éZ", style="bold")))
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.responses.render_info)
            left, top, _, _ = view.selection.bounds("responses")
            for kind, column in [
                (MouseEventType.MOUSE_DOWN, start),
                (MouseEventType.MOUSE_UP, end),
            ]:
                view.app.renderer.mouse_handlers.mouse_handlers[top][left + column](
                    MouseEvent(
                        Point(x=left + column, y=top),
                        kind,
                        MouseButton.LEFT,
                        frozenset(),
                    )
                )
            await eventually(lambda: copied)
            assert copied == [expected]
            view.handle("quit")
            await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_commands_scroll_while_frozen_and_reconcile_on_cancel(make_workspace):
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, Terminal())
        view.message("\n".join(f"command-{i:03}" for i in range(100)))
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.commands.window.render_info)
            left, top, _, _ = view.selection.bounds("commands")
            view.selection.begin("commands", left, top)
            before = view.commands.window.vertical_scroll
            view.selection.scroll(-3)
            await eventually(lambda: view.commands.window.vertical_scroll < before)
            assert view.commands.window.vertical_scroll == before - 3
            view.selection.scroll(3)
            await eventually(lambda: view.commands.window.vertical_scroll == before)
            snapshot = view.commands.text
            view.message("new-command")
            assert view.commands.text == snapshot
            view.selection.cancel()
            assert view.commands.text.endswith("new-command")
            view.handle("quit")
            await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_customer_telemetry_snapshots_bypass_onboard_queue(
    make_workspace, monkeypatch
):
    from test_customer_telemetry import links, stations

    calls = []

    async def read(options, command, **kwargs):
        calls.append(command.telemetry_command)
        kwargs["render_snapshot"](
            stations() if command.telemetry_command == "stations" else links()
        )
        return 0

    monkeypatch.setattr(cli, "_run_telemetry", read)
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, Terminal())
        view.queue.pause_reason = "user"
        for command in ("telemetry stations", "telemetry links"):
            view.handle(command)
            await view.orbit_task
        assert calls == ["stations", "links"]
        assert not view.queue.records
        assert view.queue.pause_reason == "user"
        view.response_text()
        assert "Simulated ground stations" in view.ansi
        assert "Communication links" in view.ansi


def test_workspace_uses_additional_spacecraft_dashboard(make_workspace, monkeypatch):
    browser = Mock(return_value=True)
    monkeypatch.setattr(cli.webbrowser, "open_new_tab", browser)
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, Terminal())
        view.queue.options.gsm_url = "https://ground-example.public.dphispace.com"
        view.queue.options.dashboard_path = "/grafana/example/"
        view.handle("dashboard")
        assert view.queue.records == []
    browser.assert_called_once_with("https://ground-example.public.dphispace.com/grafana/example/")
