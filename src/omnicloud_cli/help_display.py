"""One semantic help document for the read-only overlay and printed inline help."""

import argparse
import io
import os
import re
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass

from prompt_toolkit.lexers import Lexer
from rich.text import Text

from omnicloud_cli.status_display import BORDER_COLORS, HELP_STYLES


@dataclass(frozen=True)
class HelpDocument:
    lines: list[list[tuple[str, str]]]
    success: bool = True

    @property
    def text(self):
        return "\n".join("".join(text for _, text in line) for line in self.lines)

    def rich_text(self, mode):
        result = Text()
        styles = {**HELP_STYLES, "heading": f"{BORDER_COLORS[mode]} bold"}
        for index, line in enumerate(self.lines):
            if index:
                result.append("\n")
            for role, text in line:
                style = styles.get(role, "").replace("ansi", "")
                result.append(text, style=None if "NO_COLOR" in os.environ else style)
        return result


class HelpLexer(Lexer):
    def __init__(self):
        self.document = HelpDocument([])

    def lex_document(self, document):
        # Snapshot the semantic spans; a resize only changes wrapping, not content.
        lines = self.document.lines

        def line(index):
            if index >= len(lines):
                return [("", document.lines[index])]
            if "NO_COLOR" in os.environ:
                return [("", document.lines[index])]
            return [
                (f"class:help.{role}" if role else "", text)
                for role, text in lines[index]
            ]

        return line


def _overview(parser):
    lines = []

    def heading(text):
        if lines:
            lines.append([])
        lines.append([("heading", text)])

    def row(label, description, role="command"):
        lines.append(
            [
                ("", "  "),
                (role, label),
                ("", " " * max(2, 25 - len(label)) + description),
            ]
        )

    heading("Commands")
    actions = next(
        action
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    for action in actions._choices_actions:
        label = action.metavar or action.dest
        name, separator, aliases = label.partition(" (")
        lines.append(
            [
                ("", "  "),
                ("command", name),
                ("alias", separator + aliases),
                ("", " " * max(2, 25 - len(label)) + action.help),
            ]
        )
    row("help (h) [COMMAND]", "Open this reference or a command's help.")
    row("mode [real|dev]", "Show or set the selected mode; realistic aliases real.")
    row("clear (c)", "Clear the command transcript.")
    row("quit (q), exit", "Exit; pending commands are discarded.")
    lines.append([("muted", "  Example: help storage uplink")])

    heading("Queue")
    for label, description in (
        ("queue list [TARGET]", "Show both modes; filter with --mode dev|real|all."),
        (
            "queue pause / resume [TARGET]",
            "Selected mode; --mode dev|real|all overrides. Active work continues.",
        ),
        ("queue cancel ID", "Cancel pending or active work before service dispatch."),
        (
            "queue clear [TARGET]",
            "Cancel pending operations; TARGET is commands, uplink, or downlink; default all types in selected mode.",
        ),
        ("login", "Correct credentials, then use queue resume."),
    ):
        row(label, description)

    heading("Layout and shortcuts")
    lines.append([("command", "  layout right")])
    for label, description in (
        (
            "Ctrl-Space",
            "Linux convenience: switch REAL / DEV; portable: mode real|dev.",
        ),
        ("F6", "Switch focus between input and responses."),
        ("PgUp/PgDn, Ctrl-Home/End", "Scroll responses; mouse wheel also works."),
        ("Ctrl-L", "Clear commands; preserve input and responses."),
        ("Ctrl-C / Ctrl-D", "Clear input / exit on empty input."),
        ("Tab, arrows", "Show completions and select a suggestion."),
        ("F1, Ctrl+/, help", "Open help; F1 or Ctrl+/ also closes it."),
        ("j/k, ↑/↓", "Scroll help down/up."),
        ("PgUp/PgDn, Home/End", "Page through help or jump to its ends."),
        ("Drag, release", "Select within one pane; release copies; Escape cancels."),
        ("Escape", "Cancel selection, close help/completion or return to input."),
    ):
        row(label, description, "key")

    heading("Status")
    row("DEV", "Direct access, independently of IDRS (bright cyan).", "command")
    row("REAL", "Wait for IDRS connectivity (bright magenta).", "heading")
    row("● connected", "IDRS connectivity confirmed.", "good")
    row("○ disconnected", "IDRS is disconnected.", "bad")
    row("◌ unknown", "Telemetry or the status endpoint is unavailable.", "unknown")
    row("≡ N / ▶ #ID / ⏸ reason", "Pending count / active command / pause reason.")
    row(
        "· next / MODE",
        "Selected mode changed; the active command keeps its captured mode.",
        "muted",
    )
    row("↑UL / ↓DL", "Uplink / downlink; confirming waits for service success.")
    row(
        "↑UL / ↓DL sim / queue",
        "REAL S-/X-band capacity / FIFO position; sim 100% is not delivered.",
    )
    row(
        "S/X-band ● / ○ / ◌",
        "Inside / outside or no pass / unavailable forecast, in simulation UTC; not confirmed contact.",
        "muted",
    )
    return HelpDocument(lines)


def help_document(parser, words=()):
    if not words:
        return _overview(parser)
    if words[0] == "mode":
        return HelpDocument(
            [
                [("heading", "Usage: mode [real|realistic|dev]")],
                [
                    (
                        "",
                        "Show the selected mode, or set it for subsequent operations. Session only.",
                    )
                ],
            ]
        )
    output = io.StringIO()
    success = True
    with redirect_stdout(output), redirect_stderr(output):
        try:
            parser.parse_args([*words, "--help"])
        except SystemExit as error:
            success = error.code in (0, None)
    lines = []
    for text in output.getvalue().rstrip().splitlines():
        if text.startswith("usage:") or (
            text and not text.startswith(" ") and text.endswith(":")
        ):
            lines.append([("heading", text)])
        elif match := re.match(r"^(\s+)(\S.*?)(\s{2,})(\S.*)$", text):
            indent, name, gap, description = match.groups()
            role = "key" if name.startswith("-") else "command"
            lines.append([("", indent), (role, name), ("", gap + description)])
        else:
            lines.append([("", text)])
    return HelpDocument(lines, success)


def command_help(parser, words=()):
    document = help_document(parser, words)
    return document.text, document.success
