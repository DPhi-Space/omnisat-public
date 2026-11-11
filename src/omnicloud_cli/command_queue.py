"""Session-local FIFO execution, independent of terminal input and GSM polling."""

import argparse
import asyncio
import json
import os
import shlex
import shutil
import stat
import time
from contextlib import AsyncExitStack
from dataclasses import dataclass, field

import httpx
from prompt_toolkit import PromptSession
from prompt_toolkit.formatted_text import fragment_list_to_text
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.patch_stdout import patch_stdout

from omnicloud_cli.completion import CustomerCompleter
from omnicloud_cli.credentials import read_password
from omnicloud_cli.gsm_connection import DevModeForbiddenError
from omnicloud_cli.keycloak_auth import AuthenticationError
from omnicloud_cli.presentation import render_record
from omnicloud_cli.status_display import (
    TERMINAL_STYLE,
    prompt_fragments,
    queue_fragments,
    transfer_fragments,
)
from omnicloud_cli.transfer_progress import TransferProgress


@dataclass
class QueuedCommand:
    id: int
    args: argparse.Namespace = field(repr=False)
    state: str = "pending"
    mode: str | None = None
    result: object = field(default=None, repr=False)
    error: str | None = None
    transfer: TransferProgress | None = None


def capture_inputs(args):
    """Validate local files; snapshot configuration documents, stream uploads later."""
    from omnicloud_cli import command_line as cli

    if args.command == "exec":
        raise ValueError(
            "run exec is not supported in the queue; use a direct terminal."
        )
    if args.command == "telemetry":
        raise ValueError(
            "Orbital telemetry is a foreground read, not a queued onboard command."
        )
    for name in ("workload", "request"):
        path = getattr(args, name, None)
        if path is not None:
            path = path.expanduser().absolute()
            if not stat.S_ISREG(path.stat().st_mode):
                raise ValueError(
                    "Queued input must be a regular file (no streams or devices)."
                )
            if name == "workload":
                args.input_spec = cli._workload_spec(path)
            else:
                args.input_request = cli._build_request(path)
    if args.command == "storage":
        action = args.storage_command
        if action == "delete" and not args.yes:
            raise ValueError(
                "Queued storage deletion requires --yes; use a one-shot command "
                "for interactive confirmation."
            )
        remote = getattr(args, "remote_path", None)
        if remote is not None:
            cli.CustomerControllerClient._validate_remote_path(remote)
        if action == "files" and args.path is not None:
            cli.CustomerControllerClient._validate_remote_path(args.path)
        if action in {"uplink", "downlink"}:
            args.local_path = args.local_path.expanduser().absolute()
        if action == "uplink":
            if not stat.S_ISREG(args.local_path.stat().st_mode):
                raise ValueError(
                    "Queued uplink requires a regular file (no streams or devices)."
                )
            args.input_size = args.local_path.stat().st_size
        if action == "downlink":
            if args.local_path.is_dir():
                raise ValueError("Downlink destination is a directory.")
            parent = args.local_path.parent
            while not parent.exists():
                parent = parent.parent
            if not parent.is_dir() or not os.access(parent, os.W_OK):
                raise ValueError("Downlink destination parent is not writable.")
    return args


class CommandQueue:
    def __init__(
        self, options, status, transport, session_options, output, *, password=None
    ):
        self.options, self.status, self.transport = options, status, transport
        self.session_options, self.output = session_options, output
        self.records = []
        self.active = None
        self.pause_reason = None
        self.authentication = "not authenticated"
        self.password = password or os.environ.get("KEYCLOAK_PASSWORD")
        self.needs_credentials = False
        self.changed = asyncio.Event()
        self.invalidate = lambda: None
        self.sessions = AsyncExitStack()
        self.clients = None
        self.known_run_ids = set()
        self.known_build_ids = set()
        self.acceptance = output
        self.render = None
        self.progress_timer = None
        self.command_task = None
        from omnicloud_cli.pass_predictions import PassPredictions

        self.predictions = PassPredictions(self)
        if self.transport is not None:
            self.transport.invalidate = self.notify

    @property
    def pending(self):
        return [record for record in self.records if record.state == "pending"]

    def notify(self):
        self.predictions.changed()
        self.changed.set()
        self.invalidate()

    def label(self):
        return fragment_list_to_text(self.formatted_label())

    def footer_width(self):
        from prompt_toolkit.application.current import get_app_or_none

        app = get_app_or_none()
        return (
            app.output.get_size().columns if app else shutil.get_terminal_size().columns
        )

    def formatted_label(self):
        fragments = queue_fragments(
            self.status.mode,
            self.status.connection,
            len(self.pending),
            self.active.id if self.active else None,
            self.pause_reason,
            active_mode=self.active.mode if self.active else None,
            authentication=(
                self.authentication
                if not getattr(self.transport, "waiting", False)
                else None
            ),
        )
        if self.active and self.active.transfer:
            from prompt_toolkit.application.current import get_app_or_none
            from prompt_toolkit.formatted_text import fragment_list_width

            app = get_app_or_none()
            width = (
                app.output.get_size().columns
                if app
                else shutil.get_terminal_size().columns
            )
            remaining = width - fragment_list_width(fragments) - 1
            right = transfer_fragments(
                self.active.transfer, remaining, tick=int(time.monotonic() * 4)
            )
            if right:
                fragments.extend(
                    [
                        (
                            "",
                            " "
                            * max(
                                1,
                                width
                                - fragment_list_width(fragments)
                                - fragment_list_width(right),
                            ),
                        )
                    ]
                )
                fragments.extend(right)
        fragments.extend(self.predictions.fragments(self.footer_width()))
        return fragments

    def transfer_update(self, snapshot: TransferProgress) -> None:
        if self.active is None:
            return
        previous = self.active.transfer
        self.active.transfer = snapshot
        if previous is None or previous.phase != snapshot.phase:
            self.invalidate()
        if self.progress_timer is None:
            self.progress_timer = asyncio.get_running_loop().call_later(
                0.25, self.refresh_transfer
            )

    def refresh_transfer(self):
        self.progress_timer = None
        if self.active and self.active.transfer:
            self.invalidate()
            self.progress_timer = asyncio.get_running_loop().call_later(
                0.25, self.refresh_transfer
            )

    def toggle_mode(self):
        mode = "dev" if self.status.mode == "realistic" else "realistic"
        self.status.mode = self.options.mode = mode
        self.session_options["mode"] = mode
        self.notify()
        return mode

    def submit(self, args):
        record = QueuedCommand(len(self.records) + 1, capture_inputs(args))
        self.records.append(record)
        self.acceptance(f"#{record.id} {record.args.command} queued")
        self.notify()
        return record

    def control(self, words):
        if words == ["list"]:
            for record in self.records:
                self.output(
                    f"#{record.id} {record.state}: {record.args.command}"
                    + (f" — {record.error}" if record.error else "")
                )
                if record.result is not None:
                    self.output(
                        f"#{record.id} result: "
                        + json.dumps(record.result, default=str)
                    )
            if not self.records:
                self.output("Queue is empty.")
        elif words == ["pause"]:
            self.pause_reason = "user"
        elif words == ["resume"]:
            if self.needs_credentials:
                raise ValueError(
                    "Correct credentials with queue login before resuming."
                )
            self.pause_reason = None
        elif words == ["clear"]:
            for record in self.pending:
                record.state = "canceled"
        elif len(words) == 2 and words[0] == "cancel":
            try:
                record = next(r for r in self.records if r.id == int(words[1]))
            except (ValueError, StopIteration):
                raise ValueError("Unknown command ID.") from None
            if record is self.active and record.state == "active":
                if not self.transport.cancel_before_dispatch():
                    raise ValueError(
                        "Cancellation refused: a service request may already have been dispatched; "
                        "the command must finish or resolve its outcome."
                    )
                record.state = "canceled"
                self.command_task.cancel()
            elif record.state == "pending":
                record.state = "canceled"
            else:
                raise ValueError(
                    "Only pending or undispatched active commands can be canceled."
                )
        else:
            raise ValueError("Use queue list|pause|resume|cancel ID|clear|login.")
        self.notify()

    async def run(self):
        predictions_task = asyncio.create_task(self.predictions.run())
        try:
            while True:
                self.changed.clear()
                if self.pause_reason or not self.pending:
                    await self.changed.wait()
                    continue
                if self.clients is None and not self.password:
                    self.authentication = "credentials required (queue login)"
                    self.needs_credentials = True
                    self.pause_reason = "credentials required"
                    self.notify()
                    continue
                record = self.pending[0]
                self.active = record
                record.state = "active"
                record.error = None
                record.mode = self.status.mode
                self.transport.begin_command(mode=record.mode)
                self.notify()
                # Exactly one command task uses the shared session and transport.
                self.command_task = asyncio.create_task(self.execute(record))
                try:
                    await self.command_task
                except asyncio.CancelledError:
                    if (
                        record.state != "canceled"
                        or asyncio.current_task().cancelling()
                    ):
                        raise
                    self.output(
                        f"#{record.id} canceled before service dispatch. "
                        "Local waiting stopped; any token issuance is not undone."
                    )
                finally:
                    self.command_task = None
                    self.active = None
                    self.notify()
        finally:
            predictions_task.cancel()
            await asyncio.gather(predictions_task, return_exceptions=True)
            await self.sessions.aclose()
            self.password = None

    async def execute(self, record):
        from omnicloud_cli import command_line as cli

        authenticating = self.clients is None
        try:
            if authenticating:
                self.authentication = "authenticating"
                self.notify()
                self.clients = await self.sessions.enter_async_context(
                    cli._session(
                        self.options.username,
                        self.options.tenant,
                        password=self.password,
                        **{**self.session_options, "mode": record.mode},
                    )
                )
                self.authentication = "authenticated"
            authenticating = False
            client, billing = self.clients
            result = await cli._execute(
                client,
                record.args,
                billing_client=billing,
                transfer_progress=self.transfer_update,
                progress=lambda message: self.output(f"#{record.id}: {message}"),
            )
            record.result = result
            record.state = "completed"
            if self.render is None:
                self.output(f"#{record.id} completed:")
            cli._remember_run_ids(
                result, self.known_run_ids, tenant=self.options.tenant
            )
            cli._remember_build_ids(
                result, self.known_build_ids, tenant=self.options.tenant
            )
            if self.render is not None:
                self.render(record)
            else:
                render_record(record, cli.console)
            if (
                record.args.command == "wait"
                and isinstance(result, dict)
                and result.get("phase") in {"Failed", "Canceled"}
            ):
                raise RuntimeError(
                    "Remote operation finished with phase " + result["phase"]
                )
        except asyncio.CancelledError:
            if record.state != "canceled":
                raise
            if authenticating:
                self.authentication = "not authenticated"
            raise
        except DevModeForbiddenError as error:
            if authenticating:
                self.authentication = "not authenticated"
                self.clients = None
                await self.sessions.aclose()
            record.error = str(error)
            if error.retry_safe:
                record.error += " Then run queue resume."
            record.state = "pending" if error.retry_safe else "unknown"
            self.pause_reason = (
                "DEV unavailable" if error.retry_safe else "unknown outcome"
            )
            self.output(f"#{record.id} {record.state}: {record.error}")
        except (
            AuthenticationError,
            ValueError,
            RuntimeError,
            httpx.HTTPError,
            OSError,
        ) as error:
            auth_error = isinstance(error, AuthenticationError) or (
                isinstance(error, httpx.HTTPStatusError)
                and (
                    error.response.status_code == 401
                    or (
                        "/keycloak/" in error.request.url.path
                        and error.response.status_code in (400, 403)
                    )
                )
            )
            unknown = "Outcome unknown" in str(
                error
            ) or "earlier requests may have executed" in str(error)
            if authenticating:
                self.authentication = "not authenticated"
                record.error = "Authentication could not complete."
            elif auth_error:
                record.error = (
                    "Authentication failed. Use queue login to correct credentials."
                )
            else:
                record.error = cli._format_error(error)
            record.state = "unknown" if unknown else "failed"
            if auth_error or (authenticating and isinstance(error, ValueError)):
                # No service command has started during initial authentication.
                if authenticating:
                    record.state = "pending"
                self.needs_credentials = True
                self.password = None
                self.authentication = "correction required"
                self.pause_reason = "authentication"
                self.clients = None
                await self.sessions.aclose()
            elif unknown or getattr(self.options, "error_policy", "continue") == "fail":
                self.pause_reason = "unknown outcome" if unknown else "command failed"
            self.output(f"#{record.id} {record.state}: {record.error}")
        finally:
            record.transfer = None
            if self.progress_timer is not None:
                self.progress_timer.cancel()
                self.progress_timer = None
            self.active = None
            self.notify()

    async def close(self, worker):
        if self.active is not None and self.active.state != "canceled":
            waiting_transfer = (
                self.active.transfer is not None
                and self.active.transfer.phase
                in {
                    "submitting",
                    "queued",
                    "fetching",
                    "fetch_queued",
                    "waiting_channel",
                    "simulating",
                    "authenticating",
                }
                and not self.transport.service_started
            )
            self.active.state = "canceled" if waiting_transfer else "unknown"
            self.output(
                f"#{self.active.id} transfer stopped; its waiting ticket will be canceled or expire."
                if waiting_transfer
                else f"#{self.active.id} interrupted during shutdown; remote work may have taken effect."
            )
        for record in self.pending:
            record.state = "canceled"
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


async def queue_prompt(options, status, transport, session_options):
    from omnicloud_cli.workspace import Workspace, suitable_terminal

    # Tests and redirected terminals can retain the established line-mode reader.
    if getattr(options, "layout", None) is not None and suitable_terminal():
        await Workspace(options, status, transport, session_options).run()
        return
    from omnicloud_cli import command_line as cli

    if getattr(options, "layout", "inline") != "inline":
        cli.console.print("Split workspace unavailable on this terminal; using inline.")
    await inline_queue_prompt(options, status, transport, session_options)


async def inline_queue_prompt(options, status, transport, session_options):
    from omnicloud_cli import command_line as cli
    from omnicloud_cli.help_display import help_document

    session_options = dict(session_options)
    password = session_options.pop("password", None)
    queue = CommandQueue(
        options,
        status,
        transport,
        session_options,
        lambda message: cli.console.print(message, markup=False),
        password=password,
    )
    queue.known_run_ids.update(cli._cached_ids(options.tenant, "run"))
    queue.known_build_ids.update(cli._cached_ids(options.tenant, "build"))

    parser = cli._command_parser()
    bindings = KeyBindings()

    @bindings.add("c-@")
    def toggle_mode(event):
        try:
            queue.toggle_mode()
        except ValueError as error:
            queue.output(str(error))

    @bindings.add("f1")
    @bindings.add("c-_")
    def inline_help(event):
        cli.console.print(help_document(parser).rich_text(status.mode))

    session = PromptSession(
        completer=CustomerCompleter(
            queue.known_run_ids, queue.known_build_ids, queue_controls=True
        ),
        bottom_toolbar=queue.formatted_label,
        style=TERMINAL_STYLE,
        key_bindings=bindings,
    )
    queue.invalidate = session.app.invalidate
    previous = status.invalidate
    status.invalidate = queue.notify
    worker = asyncio.create_task(queue.run())
    with patch_stdout(raw=True):
        cli.console.print(
            "OmniCloud shell ready. Type help or queue list; quit discards pending commands."
        )
        try:
            while True:
                try:
                    line = await session.prompt_async(prompt_fragments(status.mode))
                    words = shlex.split(line)
                    if not words:
                        continue
                    if words in (["quit"], ["exit"], ["q"]):
                        return
                    if words in (["clear"], ["c"]):
                        cli.console.clear()
                    elif words[0] == "layout":
                        if words != ["layout", "right"]:
                            raise ValueError("Only layout right is supported.")
                        cli.console.print("This terminal supports inline output only.")
                    elif words == ["queue", "login"]:
                        if queue.active is not None:
                            raise ValueError(
                                "Wait for the active command before correcting credentials."
                            )
                        queue.pause_reason = "credentials update"
                        queue.notify()
                        password = await read_password(
                            use_environment=False,
                            input=session.input,
                            output=session.output,
                            bottom_toolbar=queue.formatted_label,
                        )
                        await queue.sessions.aclose()
                        queue.clients = None
                        queue.password = password
                        queue.needs_credentials = False
                        queue.authentication = "not authenticated"
                        queue.output(
                            "Credentials updated. Use queue resume to dispatch."
                        )
                        queue.notify()
                    elif words[0] == "queue":
                        queue.control(words[1:])
                    elif words[0] in {"help", "h"}:
                        cli.console.print(
                            help_document(parser, words[1:]).rich_text(status.mode)
                        )
                    elif help_args := cli._interactive_help_arguments(words):
                        cli.console.print(
                            help_document(parser, help_args[:-1]).rich_text(status.mode)
                        )
                    else:
                        command = parser.parse_args(words)
                        if command.command == "telemetry":
                            await cli._run_orbit(
                                options, command, password=queue.password
                            )
                        else:
                            queue.submit(command)
                except KeyboardInterrupt:
                    cli.console.print(
                        "Input cleared. Background execution continues; use queue controls."
                    )
                except EOFError:
                    return
                except SystemExit:
                    pass
                except (ValueError, RuntimeError, httpx.HTTPError, OSError) as error:
                    cli.console.print(cli._format_error(error), markup=False)
        finally:
            status.invalidate = previous
            await queue.close(worker)
