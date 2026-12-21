"""Interactive views over the customer queue; terminal changes never restart work."""

import asyncio
import io
import json
import os
import shlex
import sys
from bisect import bisect_right
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass

import httpx
from prompt_toolkit import Application
from prompt_toolkit.application import in_terminal
from prompt_toolkit.data_structures import Point
from prompt_toolkit.document import Document
from prompt_toolkit.filters import Condition
from prompt_toolkit.formatted_text import ANSI, FormattedText, fragment_list_width
from prompt_toolkit.formatted_text.utils import split_lines
from prompt_toolkit.history import DummyHistory, InMemoryHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import HSplit, Layout, ScrollOffsets, VSplit, Window
from prompt_toolkit.layout.containers import (
    ConditionalContainer,
    DynamicContainer,
    Float,
    FloatContainer,
)
from prompt_toolkit.layout.controls import FormattedTextControl, UIContent
from prompt_toolkit.layout.dimension import Dimension
from prompt_toolkit.layout.menus import CompletionsMenu
from prompt_toolkit.layout.processors import PasswordProcessor
from prompt_toolkit.mouse_events import MouseEventType
from prompt_toolkit.widgets import Frame, TextArea
from rich.console import Console
from rich.text import Text

from omnicloud_cli.command_queue import CommandQueue
from omnicloud_cli.completion import CustomerCompleter
from omnicloud_cli.credentials import read_password
from omnicloud_cli.help_display import HelpLexer, help_document
from omnicloud_cli.help_display import command_help as command_help
from omnicloud_cli.presentation import render_record
from omnicloud_cli.selection import PaneSelection, SelectionProcessor
from omnicloud_cli.status_display import TERMINAL_STYLE, prompt_fragments

LAYOUTS = ("right",)


def suitable_terminal():
    return (
        sys.stdin.isatty() and sys.stdout.isatty() and os.environ.get("TERM") != "dumb"
    )


@dataclass
class ResponseEntry:
    render: object
    width: int | None = None
    ansi: str = ""
    fragments: object = None
    lines: int = 0


class ResponseControl(FormattedTextControl):
    def __init__(self, workspace):
        self.workspace = workspace
        self._response_snapshot = None
        self._response_lines = [[]]
        self._response_preferred_width = 0
        super().__init__(
            workspace.response_text,
            focusable=True,
            get_cursor_position=lambda: Point(x=0, y=workspace.position()),
        )

    def _index_response(self):
        # FormattedTextControl scans and splits every fragment on each redraw.
        # Responses are immutable snapshots, so index once per content/width
        # change and let Window request just the visible lines while scrolling.
        snapshot = self.workspace.response_text()
        if snapshot is not self._response_snapshot:
            self._response_lines = list(split_lines(snapshot))
            self._response_preferred_width = max(
                (fragment_list_width(line) for line in self._response_lines), default=0
            )
            self._response_snapshot = snapshot

    def preferred_width(self, max_available_width):
        self._index_response()
        return self._response_preferred_width

    def create_content(self, width, height):
        self._index_response()
        lines = self._response_lines
        return UIContent(
            get_line=lambda index: self.workspace.selection.highlight(
                "responses", index, lines[index]
            ),
            line_count=len(lines),
            cursor_position=Point(x=0, y=self.workspace.position()),
            show_cursor=False,
        )

    def mouse_handler(self, mouse_event):
        if mouse_event.event_type == MouseEventType.SCROLL_UP:
            self.workspace.scroll(-1)
        elif mouse_event.event_type == MouseEventType.SCROLL_DOWN:
            self.workspace.scroll(1)
        else:
            return NotImplemented


class Workspace:
    def __init__(
        self, options, status, transport, session_options, *, input=None, output=None
    ):
        from omnicloud_cli import command_line as cli

        self.preference = getattr(options, "layout", "right")
        self.status = status
        self.parser = cli._command_parser()
        self.terminal_input, self.terminal_output = input, output
        self.entries = []
        self.command_lines = []
        self.revision = 0
        self.formatted_revision = -1
        self.response_width = None
        self.response_height = 19
        self.entry_starts = []
        self.formatted_response = FormattedText([])
        self.help_visible = False
        self.help_focus = None
        self.ansi = ""
        self.line_count = 1
        self.follow = True
        self.response_position = 0
        self.app = None
        self.done = False
        self.login_future = None
        self.local_tasks = set()
        self.orbit_task = None
        self.local_output = False
        self.shutdown_messages = []
        session_options = dict(session_options)
        password = session_options.pop("password", None)
        self.queue = CommandQueue(
            options,
            status,
            transport,
            session_options,
            self.execution_message,
            password=password,
        )
        self.queue.acceptance = self.acceptance
        self.queue.render = self.result
        self.queue.known_run_ids.update(cli._cached_ids(options.tenant, "run"))
        self.queue.known_build_ids.update(cli._cached_ids(options.tenant, "build"))
        self.input = TextArea(
            height=1,
            multiline=False,
            wrap_lines=False,
            history=InMemoryHistory(),
            completer=CustomerCompleter(
                self.queue.known_run_ids,
                self.queue.known_build_ids,
                queue_controls=True,
                import_hints=self.queue.import_hints,
            ),
            complete_while_typing=True,
            accept_handler=self.accept,
        )
        self.selection = PaneSelection(self)
        self.commands = TextArea(
            read_only=True, input_processors=[SelectionProcessor(self.selection)]
        )
        self.commands.window.dont_extend_height = Condition(lambda: True)
        self.help_lexer = HelpLexer()
        self.help = TextArea(read_only=True, lexer=self.help_lexer)
        self.password = TextArea(
            height=1,
            multiline=False,
            prompt="Password: ",
            history=DummyHistory(),
            input_processors=[PasswordProcessor()],
            accept_handler=self.accept_password,
        )
        self.response_control = ResponseControl(self)
        self.responses = Window(
            self.response_control,
            wrap_lines=False,
            always_hide_cursor=True,
            get_vertical_scroll=lambda window: self.position(),
            scroll_offsets=ScrollOffsets(top=0, bottom=0),
        )

    def dimensions(self):
        if self.app:
            size = self.app.output.get_size()
            return size.columns, size.rows
        return 80, 24

    def invalidate(self):
        if self.app:
            self.app.invalidate()

    def append(self, render):
        self.entries.append(ResponseEntry(render))
        self.revision += 1
        self.reconcile_responses()
        self.invalidate()

    def message(self, message):
        self.acceptance(message)

    def execution_message(self, message):
        if self.local_output:
            self.message(message)
            return
        if self.done:
            self.shutdown_messages.append(message)
            return
        self.append(lambda console: console.print(Text(message)))

    def acceptance(self, message):
        self.command_lines.append(
            message.plain if isinstance(message, Text) else message
        )
        self.update_commands()

    def update_commands(self):
        if self.selection.pane == "commands":
            return
        text = "\n".join(self.command_lines)
        self.commands.buffer.set_document(
            Document(text, len(text)), bypass_readonly=True
        )
        self.invalidate()

    def result(self, record):
        def render(console):
            console.print(
                Text(
                    f"#{record.id} [{'DEV' if record.mode == 'dev' else 'REAL'}] {record.args.command} response",
                    style="bold",
                )
            )
            render_record(record, console)

        self.append(render)

    def response_text(self):
        """Rendering reads a snapshot; content and size events reconcile it."""
        return self.formatted_response

    def reconcile_responses(self, width=None, height=None):
        if self.selection.pane == "responses":
            return
        width = max(
            1, width or self.response_width or (self.dimensions()[0] - 1) * 3 // 4 - 2
        )
        height = max(1, height if height is not None else self.response_height)
        if (
            width == self.response_width
            and height == self.response_height
            and self.formatted_revision == self.revision
        ):
            return
        anchor = None
        if not self.follow and self.entry_starts:
            index = max(0, bisect_right(self.entry_starts, self.response_position) - 1)
            anchor = (index, self.response_position - self.entry_starts[index])
        changed = False
        for entry in self.entries:
            if entry.width == width:
                continue
            output = io.StringIO()
            console = Console(
                file=output,
                width=width,
                height=height,
                force_terminal=True,
                color_system="standard",
            )
            entry.render(console)
            entry.ansi = output.getvalue()
            entry.fragments = list(ANSI(entry.ansi).__pt_formatted_text__())
            entry.lines = len(entry.ansi.splitlines())
            entry.width = width
            changed = True
        if changed:
            self.entry_starts = []
            offset = 0
            fragments = []
            for entry in self.entries:
                self.entry_starts.append(offset)
                offset += entry.lines
                fragments.extend(entry.fragments)
            self.ansi = "".join(entry.ansi for entry in self.entries)
            self.formatted_response = FormattedText(fragments)
            self.line_count = max(1, offset)
        if anchor and self.response_width != width:
            index, offset = anchor
            self.response_position = self.entry_starts[index] + min(
                offset, max(0, self.entries[index].lines - 1)
            )
        self.formatted_revision = self.revision
        self.response_width, self.response_height = width, height
        self.reconcile_position()

    def reconcile_position(self):
        bottom = max(0, self.line_count - self.response_height)
        self.response_position = (
            bottom if self.follow else max(0, min(self.response_position, bottom))
        )
        self.responses.vertical_scroll = self.response_position

    def position(self):
        return self.response_position

    def scroll(self, amount):
        bottom = max(0, self.line_count - self.response_height)
        self.response_position = max(0, min(bottom, self.response_position + amount))
        self.follow = self.response_position == bottom
        self.responses.vertical_scroll = self.response_position
        self.invalidate()

    def footer_text(self):
        return self.queue.formatted_label(feedback=self.selection.feedback)

    def footer_height(self):
        return len(self.queue.label().splitlines())

    def container(self):
        columns, rows = self.dimensions()
        entry = (
            self.password
            if self.login_future
            else VSplit(
                [
                    Window(
                        FormattedTextControl(
                            lambda: prompt_fragments(self.status.mode)
                        ),
                        width=6,
                    ),
                    self.input,
                ],
                height=1,
            )
        )
        footer = Window(
            FormattedTextControl(self.footer_text),
            height=self.footer_height,
        )
        if columns < 60 or rows < 12:
            return self.with_help(
                HSplit(
                    [
                        Window(FormattedTextControl("Resize to 60 columns × 12 rows.")),
                        entry,
                        footer,
                    ]
                )
            )
        command_pane = HSplit(
            [
                ConditionalContainer(
                    self.commands, filter=Condition(lambda: bool(self.command_lines))
                ),
                entry,
                Window(),
            ],
            width=Dimension(weight=1),
            height=Dimension(weight=1),
        )
        command_pane = FloatContainer(
            command_pane,
            floats=[
                Float(
                    xcursor=True,
                    ycursor=True,
                    content=CompletionsMenu(
                        max_height=8,
                        extra_filter=Condition(
                            lambda: (
                                not self.login_future
                                and not self.help_visible
                                and self.app.layout.has_focus(self.input)
                            )
                        ),
                    ),
                )
            ],
        )
        command_pane = Frame(
            command_pane,
            title="Commands",
            style=f"class:mode-{self.status.mode}",
            width=Dimension(weight=1),
            height=Dimension(weight=1),
        )
        response_pane = Frame(
            self.responses,
            title="Responses",
            style=f"class:mode-{self.status.mode}",
            width=Dimension(weight=3),
            height=Dimension(weight=1),
        )
        panes = VSplit([command_pane, response_pane], padding=1)
        return self.with_help(HSplit([panes, footer]))

    def with_help(self, body):
        return FloatContainer(
            body,
            floats=[
                Float(
                    content=ConditionalContainer(
                        Frame(
                            HSplit(
                                [
                                    self.help,
                                    Window(
                                        FormattedTextControl(self.help_hint),
                                        height=1,
                                    ),
                                ]
                            ),
                            title="Help · Ctrl+/ or F1",
                            style=f"class:mode-{self.status.mode}",
                            key_bindings=self.help_bindings(),
                            modal=True,
                        ),
                        filter=Condition(lambda: self.help_visible),
                    ),
                    width=lambda: max(1, min(100, self.dimensions()[0] - 4)),
                    height=lambda: max(1, self.dimensions()[1] - 4),
                    z_index=200000000,
                )
            ],
        )

    def show_help(self, words=()):
        document = help_document(self.parser, words)
        if not document.success:
            self.message(document.rich_text(self.status.mode))
            return
        self.help_lexer.document = document
        self.help.buffer.set_document(Document(document.text, 0), bypass_readonly=True)
        if not self.help_visible and self.app:
            self.help_focus = self.app.layout.current_control
        self.help_visible = True
        if self.app:
            self.app.layout.focus(self.help)
        self.invalidate()

    def help_hint(self):
        if self.dimensions()[0] < 80:
            return "j/k ↑/↓ · PgUp/Dn · Home/End · Esc closes"
        return "j/k ↑/↓ scroll · PgUp/PgDn page · Home/End · Esc closes"

    def close_help(self):
        self.help_visible = False
        if self.app:
            self.app.layout.focus(self.help_focus or self.input)
        self.invalidate()

    def help_bindings(self):
        bindings = KeyBindings()

        @bindings.add("escape", eager=True)
        @bindings.add("c-c")
        def close(event):
            self.close_help()

        def navigation(key, amount):
            @bindings.add(key)
            def move(event):
                document = self.help.buffer.document
                height = (
                    self.help.window.render_info.window_height
                    if self.help.window.render_info
                    else 1
                )
                step = amount(height) if callable(amount) else amount
                row = max(
                    0, min(document.line_count - 1, document.cursor_position_row + step)
                )
                self.help.buffer.cursor_position = document.translate_row_col_to_index(
                    row, 0
                )

        navigation("k", -1)
        navigation("j", 1)
        navigation("up", -1)
        navigation("down", 1)
        navigation("pageup", lambda height: -max(1, height - 1))
        navigation("pagedown", lambda height: max(1, height - 1))
        navigation("home", -sys.maxsize)
        navigation("end", sys.maxsize)
        return bindings

    def clear_commands(self):
        self.command_lines.clear()
        self.update_commands()
        self.commands.window.vertical_scroll = 0

    def set_layout(self, value):
        if value not in LAYOUTS:
            raise ValueError("Only layout right is supported.")
        self.preference = value
        self.invalidate()

    def toggle_mode(self):
        try:
            self.queue.toggle_mode()
        except ValueError as error:
            self.message(str(error))
            return
        self.invalidate()

    def bindings(self):
        bindings = KeyBindings()
        normal = Condition(lambda: not self.help_visible)

        @bindings.add("f1")
        @bindings.add("c-_")
        def help_toggle(event):
            if self.login_future:
                return
            if self.help_visible:
                self.close_help()
            else:
                self.show_help()

        @bindings.add("c-l", filter=normal)
        def clear_commands(event):
            self.clear_commands()

        @bindings.add("c-@", filter=normal)
        def toggle(event):
            self.toggle_mode()

        @bindings.add("f6", filter=normal)
        def focus(event):
            columns, rows = self.dimensions()
            if not self.login_future and columns >= 60 and rows >= 12:
                event.app.layout.focus(
                    self.input
                    if event.app.layout.has_focus(self.response_control)
                    else self.response_control
                )

        @bindings.add("escape", filter=normal)
        def escape(event):
            if self.selection.pane:
                self.selection.cancel()
                return
            if self.login_future:
                self.login_future.cancel()
            else:
                event.current_buffer.cancel_completion()
                event.app.layout.focus(self.input)

        @bindings.add("c-c", filter=normal)
        def clear_input(event):
            if self.login_future:
                self.login_future.cancel()
            else:
                self.input.buffer.reset()

        @bindings.add("c-d", filter=normal)
        def eof(event):
            if self.login_future:
                if not self.password.text:
                    self.login_future.cancel()
            elif not self.input.text:
                self.done = True
                event.app.exit()

        def navigation(key, amount):
            @bindings.add(key, filter=normal)
            def navigate(event):
                if event.app.layout.has_focus(self.response_control):
                    self.scroll(amount() if callable(amount) else amount)

        navigation(
            "pageup",
            lambda: (
                -max(1, self.responses.render_info.window_height - 1)
                if self.responses.render_info
                else -5
            ),
        )
        navigation(
            "pagedown",
            lambda: (
                max(1, self.responses.render_info.window_height - 1)
                if self.responses.render_info
                else 5
            ),
        )
        navigation("home", -sys.maxsize)
        navigation("end", sys.maxsize)
        navigation("c-home", -sys.maxsize)
        navigation("c-end", sys.maxsize)
        return bindings

    def accept(self, buffer):
        line = buffer.text
        buffer.append_to_history()
        buffer.reset()
        self.handle(line)
        return True

    def handle(self, line):
        from omnicloud_cli import command_line as cli

        if not line.strip():
            return
        self.command_lines.append("dphi> " + line)
        self.update_commands()
        output = io.StringIO()
        self.local_output = True
        try:
            words = shlex.split(line)
            if words in (["quit"], ["exit"], ["q"]):
                self.done = True
                if self.app and self.app.is_running:
                    self.app.exit()
            elif words in (["clear"], ["c"]):
                self.clear_commands()
            elif words[0] == "layout":
                if len(words) != 2:
                    raise ValueError("Only layout right is supported.")
                self.set_layout(words[1])
                self.message(f"Layout: {words[1]}.")
            elif words == ["login"]:
                if not self.login_future:
                    self.queue.begin_login()
                    task = asyncio.create_task(self.login())
                    self.local_tasks.add(task)
                    task.add_done_callback(self.local_tasks.discard)
            elif words[0] == "mode":
                self.queue.mode_command(words[1:])
            elif words[0] == "queue":
                self.queue.control(words[1:])
            elif words[0] in {"help", "h"}:
                self.show_help(words[1:])
            elif help_args := cli._interactive_help_arguments(words):
                self.show_help(help_args[:-1])
            elif "--help" in words or "-h" in words:
                self.show_help([word for word in words if word not in {"--help", "-h"}])
            else:
                with redirect_stdout(output), redirect_stderr(output):
                    command = self.parser.parse_args(words)
                    if command.command == "docs":
                        cli._open_browser(cli._DOCS_URL)
                    elif command.command == "dashboard":
                        cli._open_dashboard(
                            self.queue.options.gsm_url,
                            getattr(self.queue.options, "dashboard_path", None),
                        )
                    elif command.command == "telemetry":
                        if self.orbit_task is not None:
                            raise ValueError("A telemetry view is already active.")
                        self.orbit_task = asyncio.create_task(
                            self.foreground_orbit(command)
                        )
                        self.local_tasks.add(self.orbit_task)
                        self.orbit_task.add_done_callback(self.local_tasks.discard)
                    else:
                        self.queue.submit(command)
        except SystemExit:
            pass
        except (ValueError, OSError) as error:
            self.message(str(error))
        finally:
            self.local_output = False
            if output.getvalue():
                self.message(output.getvalue().rstrip())

    async def foreground_orbit(self, command):
        from omnicloud_cli import command_line as cli
        from omnicloud_cli.customer_telemetry import customer_table
        from omnicloud_cli.orbit import orbital_table

        def render(value):
            self.append(
                lambda console: console.print(
                    json.dumps(value, allow_nan=False)
                    if getattr(command, "json", False)
                    else (
                        orbital_table(value)
                        if command.telemetry_command == "orbit"
                        else customer_table(command.telemetry_command, value)
                    ),
                    markup=False,
                )
            )

        try:
            if command.watch or not self.queue.password:
                async with in_terminal():
                    await cli._run_telemetry(
                        self.queue.options,
                        command,
                        password=self.queue.password,
                        authenticator=getattr(
                            self.queue.clients[0], "_ground_auth", None
                        )
                        if self.queue.clients
                        else None,
                        render_snapshot=render,
                    )
                if command.watch:
                    self.message(
                        "Orbital watch stopped."
                        if command.telemetry_command == "orbit"
                        else "Link watch stopped."
                    )
            else:
                await cli._run_telemetry(
                    self.queue.options,
                    command,
                    password=self.queue.password,
                    authenticator=getattr(self.queue.clients[0], "_ground_auth", None)
                    if self.queue.clients
                    else None,
                    render_snapshot=render,
                )
        except (ValueError, RuntimeError, httpx.HTTPError, OSError) as error:
            self.message(cli._format_error(error))
        finally:
            self.orbit_task = None

    def accept_password(self, buffer):
        if buffer.text and self.login_future and not self.login_future.done():
            self.login_future.set_result(buffer.text)
            buffer.reset()
        return True

    async def login(self):
        queue = self.queue
        self.login_future = asyncio.get_running_loop().create_future()
        try:
            self.invalidate()
            # Rebuild before focusing the masked field, which replaces the input row.
            self.app.layout.focus(self.password)
            password = await self.login_future
            await queue.update_credentials(password)
        except asyncio.CancelledError:
            pass
        finally:
            self.password.buffer.reset()
            self.login_future = None
            queue.login_pending = False
            if self.app and self.app.is_running:
                self.app.layout.focus(self.input)
            queue.notify()

    async def run(self):
        from omnicloud_cli import command_line as cli

        if self.queue.clients is None and not self.queue.password:
            self.queue.password = await read_password()
        previous = self.status.invalidate
        self.status.invalidate = self.queue.notify
        self.queue.invalidate = self.invalidate
        worker = asyncio.create_task(self.queue.run())
        try:
            self.app = Application(
                layout=Layout(
                    DynamicContainer(self.container), focused_element=self.input
                ),
                key_bindings=self.bindings(),
                full_screen=True,
                mouse_support=True,
                style=TERMINAL_STYLE,
                input=self.terminal_input,
                output=self.terminal_output,
                before_render=self.ensure_focus,
                after_render=self.selection.install_handlers,
            )
            self.app.ttimeoutlen = 0.05
            await self.app.run_async()
        finally:
            self.selection.cancel()
            if self.selection.feedback_timer:
                self.selection.feedback_timer.cancel()
            self.done = True
            self.status.invalidate = previous
            for task in self.local_tasks:
                task.cancel()
            await asyncio.gather(*self.local_tasks, return_exceptions=True)
            await self.queue.close(worker)
            for message in self.shutdown_messages:
                cli.console.print(message, markup=False)

    def ensure_focus(self, app):
        columns, rows = self.dimensions()
        if self.selection.pane and self.selection.size != (columns, rows):
            self.selection.cancel()
        if columns >= 60 and rows >= 12:
            # Reconcile size changes before rendering; viewport accessors are pure.
            footer_height = self.footer_height()
            self.reconcile_responses(
                (columns - 1) * 3 // 4 - 2, rows - footer_height - 2
            )
        if (columns < 60 or rows < 12) and not self.help_visible:
            app.layout.focus(self.password if self.login_future else self.input)
