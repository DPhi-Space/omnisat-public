"""Regenerate CLI documentation partials; --check reports drift without writing.

Run: uv run python scripts/render_cli_examples.py [--check]
"""

import argparse
import asyncio
import json
import shlex
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from cli_output_fixtures import EXAMPLES
from prompt_toolkit.formatted_text import fragment_list_to_text
from rich.console import Console
from websockets.exceptions import ConnectionClosed

from omnicloud_cli import command_line as cli
from omnicloud_cli import control_display, exec_session
from omnicloud_cli.command_queue import CommandQueue
from omnicloud_cli.gsm_connection import DevModeForbiddenError
from omnicloud_cli.help_display import help_document
from omnicloud_cli.keycloak_auth import AuthenticationError
from omnicloud_cli.presentation import output_console
from omnicloud_cli.status_display import queue_fragments, transfer_fragments
from omnicloud_cli.transfer_progress import TransferProgress

ROOT = Path(__file__).resolve().parents[1]
DESTINATION = ROOT / "docs/_partials/cli-output"


class ExampleClock(datetime):
    """Keep rendered control validity reproducible as real time advances."""

    @classmethod
    def now(cls, tz=None):
        instant = cls(2026, 11, 5, 10, tzinfo=timezone.utc)
        return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)


async def queue_example(kind):
    lines = []
    status = SimpleNamespace(mode="dev", connection="disconnected")
    options = SimpleNamespace(
        username="example-user", tenant="tenant-a", error_policy="fail"
    )
    queue = CommandQueue(
        options, status, None, {}, lines.append, password="fictional-credential"
    )
    args = cli._command_parser().parse_args(cli._canonical_words(["workload", "list"]))
    record = queue.submit(args)
    if kind == "queue":
        queue.control(["list"])
        lines.append(queue.label())
        lines.append(
            fragment_list_to_text(
                queue_fragments(
                    "realistic",
                    "disconnected",
                    2,
                    active=1,
                    active_mode="realistic",
                    authentication="authenticating",
                )
            )
        )
        lines.append(
            fragment_list_to_text(
                queue_fragments(
                    "realistic", "connected", 1, active=1, active_mode="dev"
                )
            )
        )
    else:

        @asynccontextmanager
        async def refused(*args, **kwargs):
            if kind == "authentication":
                raise AuthenticationError("Credentials rejected")
            raise DevModeForbiddenError()
            yield  # This stub deliberately never establishes a session.

        with patch.object(cli, "_session", refused):
            await queue.execute(record)
        lines.append(queue.label())
    await queue.sessions.aclose()
    return "\n".join(lines)


async def wait_example(result):
    phases = iter(["Pending", "Running", "Succeeded"])
    lines = []

    async def get_run(_):
        return {**result, "phase": next(phases)}

    final = await cli._wait_for_terminal(
        SimpleNamespace(get_run=get_run),
        resource="run",
        resource_id=result["runId"],
        timeout=60,
        interval=0.001,
        progress=lines.append,
    )
    stream = StringIO()
    with output_console(
        Console(file=stream, width=180, color_system=None, force_terminal=False)
    ):
        cli._render(final, as_json=False)
    return "\n".join(lines) + "\n" + stream.getvalue()


async def exec_example():
    frames = iter([json.dumps({"type": "session", "id": "example-session"})])

    async def recv():
        try:
            return next(frames)
        except StopIteration:
            raise ConnectionClosed(None, None) from None

    _, message = await exec_session._receive(
        SimpleNamespace(recv=recv, close_code=4000, close_reason=""), StringIO(), {}
    )
    return message


def render(name, fixture):
    command = fixture["command"]
    custom = fixture["custom"]
    if custom in {"queue", "authentication", "mode-refusal"}:
        text = asyncio.run(queue_example(custom))
    elif custom == "wait":
        text = asyncio.run(wait_example(fixture["result"]))
    elif custom == "exec":
        text = asyncio.run(exec_example())
    elif custom == "error":
        request = httpx.Request(
            "GET",
            "https://ground.example/customer-controller/api/v1/storage/volumes/missing-volume",
        )
        response = httpx.Response(
            404,
            request=request,
            json={"detail": "storage volume was not found"},
            headers={"x-correlation-id": "00000000-0000-4000-8000-000000000004"},
        )
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as error:
            text = cli._format_error(error)
    elif custom == "help":
        stream = StringIO()
        console = Console(
            file=stream, width=fixture["width"], force_terminal=False, color_system=None
        )
        console.print(
            help_document(cli._command_parser(), ["storage"]).rich_text("dev")
        )
        text = stream.getvalue()
    elif custom == "transfer":
        text = "\n".join(
            fragment_list_to_text(
                transfer_fragments(
                    TransferProgress("uplink", transferred, 4096, phase), 60, tick=0
                )
            )
            for transferred, phase in [
                (2048, "sending"),
                (4096, "confirming"),
                (4096, "complete"),
            ]
        )
    else:
        args = cli._command_parser().parse_args(
            cli._canonical_words(shlex.split(command))
        )
        stream = StringIO()
        console = Console(
            file=stream, width=fixture["width"], force_terminal=False, color_system=None
        )
        with (
            output_console(console),
            patch.object(control_display, "datetime", ExampleClock),
        ):
            if excerpt := fixture["excerpt"]:
                # Render the same section functions used by the full command.
                data = fixture["result"]
                if excerpt == "Compute Reservations":
                    cli._render_compute_reservations(
                        cli._filter_billing_reservations(
                            data["computeReservations"], args.phase
                        )
                    )
                elif excerpt == "Compute Reservation Correction":
                    for reservation in data["computeReservations"]:
                        for correction in reservation["corrections"]:
                            console.print(
                                cli._billing_mapping_table(
                                    excerpt,
                                    {
                                        "reservationId": reservation["reservationId"],
                                        **correction,
                                    },
                                )
                            )
                elif excerpt == "Details":
                    console.print(
                        cli._billing_mapping_table(
                            excerpt,
                            {
                                key: value
                                for key, value in data.items()
                                if not isinstance(value, (dict, list))
                            },
                        )
                    )
                elif excerpt == "Tenant Enrollment":
                    cli._render_billing_tables(
                        data["enrollment"], title=excerpt, verbose=args.verbose
                    )
                else:
                    raise ValueError(f"Unknown excerpt: {excerpt}")
            elif args.command == "billing":
                cli._render_billing(
                    fixture["result"], args, as_json=getattr(args, "json", False)
                )
            else:
                kwargs = dict(fixture["render"])
                kwargs.setdefault("detail", args.command == "inspect")
                kwargs.setdefault(
                    "history", args.command in {"history", "build-history"}
                )
                kwargs.setdefault(
                    "storage_action", getattr(args, "storage_command", None)
                )
                cli._render(
                    fixture["result"], as_json=getattr(args, "json", False), **kwargs
                )
        text = stream.getvalue().rstrip()
    text = "\n".join(line.rstrip() for line in text.splitlines()).rstrip()
    assert "\x1b" not in text and "fictional-credential" not in text, name
    note = ""
    if fixture["excerpt"]:
        note += (
            f" Excerpt: **{fixture['excerpt']}**; other command sections are omitted."
        )
    if custom in {"queue", "authentication", "mode-refusal", "transfer"}:
        note += " Interactive messages or footer states shown as a sequence."
    elif custom == "wait":
        note += " One-shot progress (stderr) is followed by the final result (stdout)."
    elif custom == "exec":
        note += " Legacy direct terminal access only; unavailable through the customer service endpoint."
    prompt = (
        f"$ omnicloud-cli example-user tenant-a {command}"
        if "--json" in shlex.split(command) or custom in {"wait", "exec", "error"}
        else f"dphi> {command}"
    )
    preface = f"{note.strip()}\n\n" if note else ""
    return f"<!-- Generated by scripts/render_cli_examples.py; do not edit. -->\n\n{preface}```text\n{prompt}\n{text}\n```\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    stale = []
    expected_paths = {DESTINATION / f"_{name}.md" for name in EXAMPLES}
    obsolete = set(DESTINATION.glob("_*.md")) - expected_paths
    if obsolete:
        parser.exit(
            1,
            "Remove obsolete generated partials:\n"
            + "\n".join(str(path.relative_to(ROOT)) for path in sorted(obsolete))
            + "\n",
        )
    for name, fixture in EXAMPLES.items():
        path = DESTINATION / f"_{name}.md"
        expected = render(name, fixture)
        if not path.exists() or path.read_text() != expected:
            stale.append(str(path.relative_to(ROOT)))
            if not options.check:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(expected)
    if options.check and stale:
        parser.exit(1, "Stale CLI examples:\n" + "\n".join(stale) + "\n")
    print(f"{'Checked' if options.check else 'Rendered'} {len(EXAMPLES)} CLI examples.")


if __name__ == "__main__":
    main()
