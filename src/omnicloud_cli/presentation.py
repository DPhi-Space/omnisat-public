"""Task-local rendering destinations for one-shot, inline, and workspace views."""

from contextlib import contextmanager
from contextvars import ContextVar

from rich.console import Console

_destination = ContextVar("cli_console", default=None)


class OutputConsole:
    def __init__(self):
        self.default = Console()

    def __getattr__(self, name):
        return getattr(resolve_console(self), name)


def resolve_console(console):
    """Resolve the task's concrete Rich console for protocol-based renderers."""
    if isinstance(console, OutputConsole):
        return _destination.get() or console.default
    return console


@contextmanager
def output_console(console):
    if isinstance(console, OutputConsole):
        console = console.default
    token = _destination.set(console)
    try:
        yield
    finally:
        _destination.reset(token)


def render_record(record, console):
    from omnicloud_cli import command_line as cli

    with output_console(console):
        if record.args.command == "billing":
            cli._render_billing(record.result, record.args, as_json=False)
        else:
            cli._render(
                record.result,
                as_json=False,
                detail=record.args.command == "inspect",
                history=record.args.command in {"history", "build-history"},
                file_tree_root=cli._file_tree_root(record.args),
                storage_action=getattr(record.args, "storage_command", None),
            )
