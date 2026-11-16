"""Pane selection over cached lines, with screen-wide capture during a drag."""

import asyncio

from prompt_toolkit.layout.processors import Processor, Transformation
from prompt_toolkit.mouse_events import MouseButton, MouseEventType
from prompt_toolkit.utils import get_cwidth

from omnicloud_cli.clipboard import copy_text


class SelectionProcessor(Processor):
    def __init__(self, selection):
        self.selection = selection

    def apply_transformation(self, transformation_input):
        return Transformation(
            self.selection.highlight(
                "commands", transformation_input.lineno, transformation_input.fragments
            )
        )


class PaneSelection:
    def __init__(self, workspace):
        self.workspace = workspace
        self.pane = None
        self.start = self.end = (0, 0)
        self.lines = []
        self.size = None
        self.pointer = None
        self.origin = None
        self.saved_follow = False
        self.scrolled = False
        self.timer = None
        self.feedback_timer = None
        self.feedback = ""

    def highlight(self, pane, row, fragments):
        if self.pane != pane:
            return fragments
        start, end = sorted((self.start, self.end))
        if not start[0] <= row <= end[0]:
            return fragments
        left = start[1] if row == start[0] else 0
        right = end[1] if row == end[0] else float("inf")
        result, column = [], 0
        for fragment in fragments:
            style, text, *extra = fragment
            if "[ZeroWidthEscape]" in style:
                continue
            for char in text:
                selected = left <= column < right
                result.append((style + (" reverse" if selected else ""), char, *extra))
                column += 1
        return result

    def window(self, pane=None):
        return (
            self.workspace.responses
            if (pane or self.pane) == "responses"
            else self.workspace.commands.window
        )

    def bounds(self, pane):
        info = self.window(pane).render_info
        if info is None:
            return None
        return (info._x_offset, info._y_offset, info.window_width, info.window_height)

    def point(self, x, y):
        info = self.window().render_info
        left, top, width, height = self.bounds(self.pane)
        screen_row = max(0, min(height - 1, y - top))
        row, offset = info.visible_line_to_row_col.get(
            screen_row, (min(len(self.lines) - 1, info.vertical_scroll + screen_row), 0)
        )
        if self.pane == "responses":
            row, offset = self.workspace.position() + screen_row, 0
        row = max(0, min(len(self.lines) - 1, row))
        cells = max(0, min(width, x - left))
        text = self.plain(row)
        column, used = offset, 0
        for char in text[offset:]:
            char_width = get_cwidth(char)
            if used + char_width > cells:
                break
            used += char_width
            column += 1
        return row, column

    def plain(self, row):
        return "".join(
            fragment[1]
            for fragment in self.lines[row]
            if "[ZeroWidthEscape]" not in fragment[0]
        )

    def begin(self, pane, x, y):
        view = self.workspace
        self.pane, self.size = pane, view.dimensions()
        self.saved_follow, self.scrolled = view.follow, False
        if pane == "responses":
            view.response_control._index_response()
            self.lines = view.response_control._response_lines
            view.follow = False
        else:
            self.lines = [[("", line)] for line in view.commands.buffer.document.lines]
        self.start = self.end = self.point(x, y)
        self.pointer = self.origin = (x, y)
        self.timer = asyncio.get_running_loop().call_later(0.1, self.tick)
        view.invalidate()

    def scroll(self, amount):
        self.scrolled = True
        if self.pane == "responses":
            self.workspace.scroll(amount)
        else:
            window = self.window()
            height = window.render_info.window_height
            row = max(
                0,
                min(
                    len(self.lines) - 1,
                    window.vertical_scroll + amount + (height - 1 if amount > 0 else 0),
                ),
            )
            document = self.workspace.commands.buffer.document
            self.workspace.commands.buffer.cursor_position = (
                document.translate_row_col_to_index(row, 0)
            )
        self.workspace.invalidate()

    def tick(self):
        self.timer = None
        if self.pane is None:
            return
        x, y = self.pointer
        _, top, _, height = self.bounds(self.pane)
        amount = -1 if y <= top else (1 if y >= top + height - 1 else 0)
        if amount and self.pointer != self.origin:
            self.scroll(amount)
            self.end = self.point(x, y)
        self.timer = asyncio.get_running_loop().call_later(0.1, self.tick)

    def text(self):
        start, end = sorted((self.start, self.end))
        return "\n".join(
            self.plain(row)[
                start[1] if row == start[0] else 0 : end[1] if row == end[0] else None
            ]
            for row in range(start[0], end[0] + 1)
        )

    def cancel(self):
        if self.timer:
            self.timer.cancel()
            self.timer = None
        if self.pane == "responses" and not self.scrolled:
            self.workspace.follow = self.saved_follow
        self.pane = None
        self.lines = []
        self.workspace.update_commands()
        self.workspace.reconcile_responses()
        self.workspace.invalidate()

    async def copy(self, text):
        try:
            await copy_text(text)
            self.feedback = "Selection copied."
        except ValueError as error:
            self.feedback = str(error)
        if self.feedback_timer:
            self.feedback_timer.cancel()
        self.feedback_timer = asyncio.get_running_loop().call_later(
            4, self.clear_feedback
        )
        self.workspace.invalidate()

    def clear_feedback(self):
        self.feedback = ""
        self.workspace.invalidate()

    def mouse(self, event, original):
        kind, x, y = event.event_type, event.position.x, event.position.y
        if self.pane is not None:
            self.pointer = (x, y)
            if kind in {MouseEventType.SCROLL_UP, MouseEventType.SCROLL_DOWN}:
                self.scroll(-3 if kind == MouseEventType.SCROLL_UP else 3)
            self.end = self.point(x, y)
            if kind == MouseEventType.MOUSE_UP:
                text = self.text()
                self.cancel()
                if text:
                    task = asyncio.create_task(self.copy(text))
                    self.workspace.local_tasks.add(task)
                    task.add_done_callback(self.workspace.local_tasks.discard)
            self.workspace.invalidate()
            return None
        if (
            kind == MouseEventType.MOUSE_DOWN
            and event.button == MouseButton.LEFT
            and not self.workspace.help_visible
        ):
            if (
                self.workspace.dimensions()[0] < 60
                or self.workspace.dimensions()[1] < 12
            ):
                return original(event)
            for pane in ("commands", "responses"):
                if pane == "commands" and not self.workspace.command_lines:
                    continue
                bounds = self.bounds(pane)
                if bounds:
                    left, top, width, height = bounds
                    if left <= x < left + width and top <= y < top + height:
                        self.begin(pane, x, y)
                        return None
        return original(event)

    def install_handlers(self, app):
        # Capture motion/release even over borders, the other pane or password.
        # Only the visible screen raster is visited; history is never scanned.
        columns, rows = self.workspace.dimensions()
        handlers = app.renderer.mouse_handlers.mouse_handlers
        for y in range(rows):
            for x in range(columns):
                original = handlers[y][x]
                handlers[y][x] = lambda event, original=original: self.mouse(
                    event, original
                )
