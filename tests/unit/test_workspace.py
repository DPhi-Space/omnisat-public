import asyncio
from contextlib import asynccontextmanager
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

    def factory(pipe, output, layout="auto", mode="dev"):
        return Workspace(
            SimpleNamespace(
                layout=layout, username="alice", tenant="team", error_policy="fail"
            ),
            SimpleNamespace(mode=mode, connection="connected", invalidate=lambda: None),
            Mock(),
            {},
            input=pipe,
            output=output,
        )

    return factory


@pytest.mark.parametrize("mode", ["dev", "realistic"])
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
            await eventually(lambda: view.preference == "bottom")
            release.set()
            await eventually(lambda: view.queue.records[0].state == "completed")
            assert view.input.text == "partially typed"
            assert len(calls) == 1
            view.set_layout("auto")
            terminal.columns = 90
            view.invalidate()
            assert view.orientation() == "bottom"
            terminal.columns = 140
            assert view.orientation() == "right"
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


async def test_inline_round_trip_preserves_input_history_and_queue(make_workspace):
    terminal = Terminal()
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, terminal)
        task = asyncio.create_task(view.run())
        try:
            await eventually(lambda: view.app and view.app.is_running)
            queue = view.queue
            pipe.send_text("layout inline\n")
            await eventually(lambda: view.inline and view.app.is_running)
            pipe.send_text("unfinished")
            await asyncio.sleep(0.1)
            pipe.send_bytes(b"\x1bOP")
            await eventually(lambda: "Ctrl-L" in view.commands.text)
            assert not view.help_visible
            assert view.app.layout.current_buffer.text == "unfinished"
            pipe.send_bytes(b"\x00")
            await eventually(lambda: not view.inline and view.app.is_running)
            assert view.input.text == "unfinished"
            assert view.queue is queue
            assert "layout inline" in list(view.input.buffer.history.get_strings())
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
            view.handle("quit")
            await asyncio.wait_for(task, 2)
            assert not view.app.is_running
            assert view.queue.records[0].state == "unknown"
            assert any(
                "remote work may have taken effect" in str(message)
                for message in messages
            )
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
            view.handle("queue login")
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
            assert view.queue.pause_reason == "credentials update"
            view.handle("quit")
            await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


def input_row(view):
    screen = view.app.renderer._last_screen
    return screen.visible_windows_to_write_positions[view.input.window].ypos


@pytest.mark.parametrize("layout", ["right", "bottom"])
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
                command_width = (
                    terminal.columns // 2 if layout == "right" else terminal.columns
                )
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


@pytest.mark.parametrize("layout", ["right", "bottom"])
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
                "queue login",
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
            assert "Use layout" in local
            assert "Wait for the active command" in local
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


@pytest.mark.parametrize("layout", ["right", "bottom"])
@pytest.mark.parametrize("mode,color", [("dev", "00E5FF"), ("realistic", "FF4FD8")])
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


@pytest.mark.parametrize("layout", ["right", "bottom"])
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


@pytest.mark.parametrize("layout", ["right", "bottom", "inline"])
@pytest.mark.parametrize("mode", ["dev", "realistic"])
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
                expected = f"IDRS {icon} | ≡ 0 | ▶ —"
                await eventually(lambda: expected in screen_text(view))
                assert view.app.current_buffer.text == "partially typed"
                assert "IDRS " + icon + " connected" not in screen_text(view)
                assert "disconnected" not in screen_text(view)
                assert "unknown" not in screen_text(view)
                assert "status unavailable" not in screen_text(view)
            pipe.send_bytes(b"\x03")
            pipe.send_text("quit\n")
            await asyncio.wait_for(task, 3)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize("layout", ["right", "bottom", "inline"])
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
            if layout == "inline":
                pipe.send_bytes(b"\x00")
                await eventually(lambda: view.preference == "right")
            else:
                view.set_layout("bottom" if layout == "right" else "right")
            await eventually(lambda: view.queue.active.transfer.transferred == 49)
            release.set()
            await eventually(lambda: view.queue.records[0].state == "completed")
            assert view.queue.records[0].transfer is None
            assert "↑UL" in "".join(terminal.text)
            assert view.app.current_buffer.text == "partial"
        finally:
            release.set()
            view.done = True
            if view.app and view.app.is_running:
                view.app.exit()
            await asyncio.wait_for(task, 3)


@pytest.mark.parametrize("layout", ["right", "bottom"])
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


def test_inline_help_prints_colored_reference_once(make_workspace, monkeypatch):
    from io import StringIO

    from rich.console import Console

    from omnicloud_cli.help_display import help_document

    monkeypatch.delenv("NO_COLOR", raising=False)
    output = StringIO()
    console = Console(
        file=output,
        force_terminal=True,
        color_system="truecolor",
        no_color=False,
        width=100,
    )
    monkeypatch.setattr(cli, "console", console)
    with create_pipe_input() as pipe:
        view = make_workspace(pipe, Terminal(), layout="inline")
        view.inline = True
        view.handle("help")
        assert not view.help_visible
        assert output.getvalue().count("Commands") == 1
        assert "\x1b[" in output.getvalue()
        assert view.command_lines.count(help_document(view.parser).text) == 1
        assert "\x1b" not in view.commands.text
