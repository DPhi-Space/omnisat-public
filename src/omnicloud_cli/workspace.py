"""Interactive views over the customer queue; terminal changes never restart work."""

import asyncio
import io
import os
import shlex
import sys
from contextlib import redirect_stderr, redirect_stdout

from prompt_toolkit import Application, PromptSession
from prompt_toolkit.data_structures import Point
from prompt_toolkit.document import Document
from prompt_toolkit.filters import Condition
from prompt_toolkit.formatted_text import ANSI
from prompt_toolkit.history import DummyHistory, InMemoryHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import HSplit, Layout, VSplit, Window
from prompt_toolkit.layout.containers import (
    ConditionalContainer,
    DynamicContainer,
    Float,
    FloatContainer,
)
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.layout.dimension import Dimension
from prompt_toolkit.layout.menus import CompletionsMenu
from prompt_toolkit.layout.processors import PasswordProcessor
from prompt_toolkit.mouse_events import MouseEventType
from prompt_toolkit.patch_stdout import patch_stdout
from prompt_toolkit.widgets import Frame, TextArea
from rich.console import Console
from rich.text import Text

from omnicloud_cli.command_queue import CommandQueue
from omnicloud_cli.completion import CustomerCompleter
from omnicloud_cli.credentials import read_password
from omnicloud_cli.help_display import HelpLexer, help_document
from omnicloud_cli.help_display import command_help as command_help
from omnicloud_cli.presentation import render_record
from omnicloud_cli.status_display import TERMINAL_STYLE, prompt_fragments

LAYOUTS = ("auto", "right", "bottom", "inline")


def suitable_terminal():
    return (
        sys.stdin.isatty() and sys.stdout.isatty() and os.environ.get("TERM") != "dumb"
    )


class ResponseControl(FormattedTextControl):
    def __init__(self, workspace):
        self.workspace = workspace
        super().__init__(
            workspace.response_text,
            focusable=True,
            get_cursor_position=lambda: Point(x=0, y=workspace.position()),
        )

    def create_content(self, width, height):
        self.workspace.response_width = width
        return super().create_content(width, height)

    def mouse_handler(self, mouse_event):
        if mouse_event.event_type == MouseEventType.SCROLL_UP:
            self.workspace.scroll(-3)
        elif mouse_event.event_type == MouseEventType.SCROLL_DOWN:
            self.workspace.scroll(3)
        else:
            return NotImplemented


class Workspace:
    def __init__(
        self, options, status, transport, session_options, *, input=None, output=None
    ):
        from omnicloud_cli import command_line as cli

        self.preference = getattr(options, "layout", "auto")
        self.status = status
        self.parser = cli._command_parser()
        self.terminal_input, self.terminal_output = input, output
        self.entries = []
        self.command_lines = []
        self.revision = 0
        self.cache_key = None
        self.response_width = None
        self.help_visible = False
        self.help_focus = None
        self.ansi = ""
        self.line_count = 1
        self.follow = True
        self.response_position = 0
        self.app = None
        self.inline = False
        self.done = False
        self.login_future = None
        self.local_tasks = set()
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
            prompt=prompt_fragments(status.mode),
            history=InMemoryHistory(),
            completer=CustomerCompleter(
                self.queue.known_run_ids,
                self.queue.known_build_ids,
                queue_controls=True,
            ),
            complete_while_typing=True,
            accept_handler=self.accept,
        )
        self.commands = TextArea(read_only=True)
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
            self.response_control, wrap_lines=False, always_hide_cursor=True
        )
        self.message(
            "OmniCloud shell ready. Type help or queue list; quit discards pending commands."
        )

    def dimensions(self):
        if self.app:
            size = self.app.output.get_size()
            return size.columns, size.rows
        return 80, 24

    def orientation(self):
        if self.preference == "auto":
            return "right" if self.dimensions()[0] >= 120 else "bottom"
        return self.preference

    def invalidate(self):
        if self.app:
            self.app.invalidate()

    def append(self, render):
        self.entries.append(render)
        self.revision += 1
        if self.inline:
            from omnicloud_cli import command_line as cli

            render(cli.console)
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
        active = self.queue.active
        label = f"#{active.id} · {active.args.command}" if active else "Local output"
        self.append(lambda console: console.print(Text(f"{label}\n{message}")))

    def acceptance(self, message):
        self.command_lines.append(
            message.plain if isinstance(message, Text) else message
        )
        self.update_commands()
        if self.inline:
            from omnicloud_cli import command_line as cli

            cli.console.print(message, markup=False)

    def update_commands(self):
        text = "\n".join(self.command_lines)
        self.commands.buffer.set_document(
            Document(text, len(text)), bypass_readonly=True
        )
        self.invalidate()

    def result(self, record):
        def render(console):
            console.print(Text(f"#{record.id} · {record.args.command}", style="bold"))
            render_record(record, console)

        self.append(render)

    def response_text(self):
        width = self.response_width or max(
            1,
            (self.dimensions()[0] - 1) // 2 - 2
            if self.orientation() == "right"
            else self.dimensions()[0] - 2,
        )
        key = (width, self.revision)
        if key != self.cache_key:
            output = io.StringIO()
            console = Console(
                file=output,
                width=width,
                height=max(1, self.dimensions()[1]),
                force_terminal=True,
                color_system="standard",
            )
            for render in self.entries:
                render(console)
            self.ansi = output.getvalue()
            self.line_count = max(1, len(self.ansi.splitlines()))
            self.cache_key = key
        return ANSI(self.ansi)

    def position(self):
        return (
            self.line_count - 1
            if self.follow
            else min(self.response_position, self.line_count - 1)
        )

    def scroll(self, amount):
        self.response_text()
        info = self.responses.render_info
        height = info.window_height if info else max(1, self.dimensions()[1] - 5)
        bottom = max(0, self.line_count - height)
        top = bottom if self.follow else self.response_position
        self.response_position = max(0, min(bottom, top + amount))
        self.follow = self.response_position == bottom
        self.responses.vertical_scroll = self.response_position
        self.invalidate()

    def container(self):
        columns, rows = self.dimensions()
        entry = self.password if self.login_future else self.input
        footer = Window(FormattedTextControl(self.queue.formatted_label), height=1)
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
            width=Dimension(weight=1),
            height=Dimension(weight=1),
        )
        panes = (
            VSplit([command_pane, response_pane], padding=1)
            if self.orientation() == "right"
            else HSplit([command_pane, response_pane], padding=1)
        )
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
        if not document.success or self.inline:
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

        @bindings.add("escape")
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
        if self.inline:
            from omnicloud_cli import command_line as cli

            cli.console.clear()

    def set_layout(self, value):
        if value not in LAYOUTS:
            raise ValueError("Use layout auto|right|bottom|inline.")
        restart = (value == "inline") != self.inline
        self.preference = value
        if restart and self.app and self.app.is_running:
            self.app.exit(result="layout")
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
            if not self.login_future:
                self.set_layout("bottom" if self.orientation() == "right" else "right")

        @bindings.add("f6", filter=normal)
        def focus(event):
            columns, rows = self.dimensions()
            if (
                not self.login_future
                and not self.inline
                and columns >= 60
                and rows >= 12
            ):
                event.app.layout.focus(
                    self.input
                    if event.app.layout.has_focus(self.response_control)
                    else self.response_control
                )

        @bindings.add("escape", filter=normal)
        def escape(event):
            if self.login_future:
                self.login_future.cancel()
            else:
                event.current_buffer.cancel_completion()
                event.app.layout.focus(
                    self.input if not self.inline else event.app.layout.buffer
                )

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
                if not self.inline and event.app.layout.has_focus(
                    self.response_control
                ):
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
        self.command_lines.append("cc-cli> " + line)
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
                    raise ValueError("Use layout auto|right|bottom|inline.")
                self.set_layout(words[1])
                self.message(f"Layout: {words[1]}.")
            elif words == ["queue", "login"]:
                if self.queue.active:
                    raise ValueError(
                        "Wait for the active command before correcting credentials."
                    )
                if not self.login_future:
                    task = asyncio.create_task(self.login())
                    self.local_tasks.add(task)
                    task.add_done_callback(self.local_tasks.discard)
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
                    self.queue.submit(self.parser.parse_args(words))
        except SystemExit:
            pass
        except (ValueError, OSError) as error:
            self.message(str(error))
        finally:
            self.local_output = False
            if output.getvalue():
                self.message(output.getvalue().rstrip())

    def accept_password(self, buffer):
        if buffer.text and self.login_future and not self.login_future.done():
            self.login_future.set_result(buffer.text)
            buffer.reset()
        return True

    async def login(self):
        queue = self.queue
        queue.pause_reason = "credentials update"
        queue.notify()
        self.login_future = asyncio.get_running_loop().create_future()
        try:
            self.invalidate()
            # Rebuild before focusing the masked field, which replaces the input row.
            self.app.layout.focus(self.password)
            password = await self.login_future
            await queue.sessions.aclose()
            queue.clients = None
            queue.password = password
            queue.needs_credentials = False
            queue.authentication = "not authenticated"
            self.message("Credentials updated. Use queue resume to dispatch.")
        except asyncio.CancelledError:
            pass
        finally:
            self.password.buffer.reset()
            self.login_future = None
            if self.app and self.app.is_running:
                self.app.layout.focus(self.input)
            queue.notify()

    async def run(self):
        from omnicloud_cli import command_line as cli

        if not self.queue.password:
            self.queue.password = await read_password()
        previous = self.status.invalidate
        self.status.invalidate = self.queue.notify
        self.queue.invalidate = self.invalidate
        worker = asyncio.create_task(self.queue.run())
        try:
            while not self.done:
                self.inline = self.preference == "inline"
                if self.inline:
                    await self.run_inline()
                else:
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
                    )
                    await self.app.run_async()
        finally:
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
        if (columns < 60 or rows < 12) and not self.help_visible:
            app.layout.focus(self.password if self.login_future else self.input)

    async def run_inline(self):
        from omnicloud_cli import command_line as cli

        bindings = KeyBindings()

        @bindings.add("c-@")
        def split(event):
            self.input.buffer.set_document(event.current_buffer.document)
            self.preference = "right"
            event.app.exit(result=None)

        @bindings.add("f1")
        @bindings.add("c-_")
        def inline_help(event):
            self.show_help()

        session = PromptSession(
            history=self.input.buffer.history,
            completer=self.input.buffer.completer,
            bottom_toolbar=self.queue.formatted_label,
            style=TERMINAL_STYLE,
            input=self.terminal_input,
            output=self.terminal_output,
            key_bindings=bindings,
        )
        self.app = session.app
        with patch_stdout(raw=True):
            for line in self.command_lines:
                cli.console.print(line, markup=False)
            for render in self.entries:
                render(cli.console)
            while not self.done and self.preference == "inline":
                try:
                    line = await session.prompt_async(
                        prompt_fragments(self.status.mode), default=self.input.text
                    )
                    if line is None:
                        continue
                    self.input.buffer.reset()
                    if shlex.split(line) == ["queue", "login"]:
                        if self.queue.active:
                            self.message(
                                "Wait for the active command before correcting credentials."
                            )
                            continue
                        self.queue.pause_reason = "credentials update"
                        self.queue.notify()
                        password = await read_password(
                            use_environment=False,
                            input=session.input,
                            output=session.output,
                        )
                        await self.queue.sessions.aclose()
                        self.queue.clients = None
                        self.queue.password = password
                        self.queue.needs_credentials = False
                        self.queue.authentication = "not authenticated"
                        self.message(
                            "Credentials updated. Use queue resume to dispatch."
                        )
                    else:
                        self.handle(line)
                except ValueError as error:
                    self.message(str(error))
                except KeyboardInterrupt:
                    self.input.buffer.reset()
                except EOFError:
                    self.done = True
