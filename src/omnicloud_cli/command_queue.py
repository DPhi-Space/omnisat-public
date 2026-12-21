"""Session-local FIFO execution, independent of terminal input and GSM polling."""

import argparse
import asyncio
import json
import os
import shlex
import shutil
import stat
import time
from contextlib import AsyncExitStack, nullcontext
from dataclasses import dataclass, field

import httpx
from prompt_toolkit import PromptSession
from prompt_toolkit.formatted_text import fragment_list_to_text
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.patch_stdout import patch_stdout

from omnicloud_cli import import_completion
from omnicloud_cli.completion import CustomerCompleter
from omnicloud_cli.gsm_connection import DevModeForbiddenError, has_unknown_outcome
from omnicloud_cli.keycloak_auth import AuthenticationError
from omnicloud_cli.presentation import render_record
from omnicloud_cli.status_display import (
    TERMINAL_STYLE,
    mode_fragments,
    prompt_fragments,
    status_fragments,
    transfer_fragments,
)
from omnicloud_cli.transfer_gate import TransferCanceled, TransferOutcomeUnknown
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
    queue_name: str = "commands"
    context: object = field(default=None, repr=False)


@dataclass
class QueueState:
    name: str
    mode: str = "real"
    active: QueuedCommand | None = None
    pause_reason: str | None = None
    task: object = field(default=None, repr=False)
    changed: asyncio.Event = field(default_factory=asyncio.Event, repr=False)


def capture_inputs(args):
    """Validate local files; snapshot configuration documents, stream uploads later."""
    from omnicloud_cli import command_line as cli

    if args.command == "exec":
        raise ValueError(
            "run exec is not supported in the queue; use a direct terminal."
        )
    if args.command == "telemetry":
        raise ValueError(
            "Ground telemetry is a foreground read, not a queued onboard command."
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
    if args.command == "delete-definition" and not args.yes:
        raise ValueError(
            "Queued Workload Definition deletion requires --yes; use a one-shot command "
            "for interactive confirmation."
        )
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
        self.session_options, self.output = dict(session_options), output
        self.records = []
        self.activity = getattr(options, "activity_recorder", None)
        self.activity_records = {}
        self.queues = {
            (mode, name): QueueState(name, mode)
            for mode in ("real", "dev")
            for name in ("commands", "uplink", "downlink")
        }
        self._session_lock = asyncio.Lock()
        self.pause_reason = None
        self.authentication = "not authenticated"
        self.password = password or os.environ.get("KEYCLOAK_PASSWORD")
        self.needs_credentials = False
        self.login_pending = False
        self.invalidate = lambda: None
        self.sessions = AsyncExitStack()
        self.clients = self.session_options.pop("authenticated_clients", None)
        self.mode_clients = {self.status.mode: self.clients} if self.clients else {}
        if self.clients is not None:
            self.authentication = "authenticated"
            self.password = None
        self.status.credentials = self._status_credentials
        self.known_run_ids = set()
        self.known_build_ids = set()
        self.acceptance = output
        self.render = None
        self.progress_timer = None
        from omnicloud_cli.pass_predictions import PassPredictions

        self.predictions = PassPredictions(self)
        from omnicloud_cli.simulation_clock import SimulationClock

        self.clock = SimulationClock(self)
        if self.transport is not None:
            self.transport.invalidate = self.notify

    def import_hints(self):
        clients = self.mode_clients.get(self.status.mode)
        identity = (
            import_completion.identity_for_token(
                getattr(clients[0], "access_token", None)
            )
            if clients
            else None
        )
        return import_completion.hints(getattr(self.options, "gsm_url", None), identity)

    def _status_credentials(self):
        client = self.clients[0] if self.clients else None
        return (
            getattr(client, "access_token", None),
            getattr(client, "_refresh_identity", None),
        )

    @property
    def active(self):
        """A representative active operation for global idle checks only."""
        return next((q.active for q in self.queues.values() if q.active), None)

    @property
    def pause_reason(self):
        return next(
            (q.pause_reason for q in self.queues.values() if q.pause_reason), None
        )

    @pause_reason.setter
    def pause_reason(self, value):
        for target in self.queues.values():
            target.pause_reason = value

    @property
    def pending(self):
        return [record for record in self.records if record.state == "pending"]

    def publish_activity(self):
        for record_id, (record, operation) in list(self.activity_records.items()):
            state = record.state
            if state == "active" and record.context and record.context.waiting:
                state = "waiting_for_contact"
            operation.observe(state, result=record.result)
            if operation.summary.finished_at is not None:
                del self.activity_records[record_id]

    def notify(self):
        self.publish_activity()
        self.predictions.changed()
        self.clock.changed()
        for state in self.queues.values():
            state.changed.set()
        self.invalidate()

    def label(self):
        return fragment_list_to_text(self.formatted_label())

    def footer_width(self):
        from prompt_toolkit.application.current import get_app_or_none

        app = get_app_or_none()
        return (
            app.output.get_size().columns if app else shutil.get_terminal_size().columns
        )

    def formatted_label(self, *, feedback=""):
        from prompt_toolkit.utils import get_cwidth

        def cell_width(cell):
            return get_cwidth(fragment_list_to_text(cell))

        width = self.footer_width()
        fragments = list(mode_fragments(self.status.mode))
        if feedback:
            fragments.append(("", "    " + feedback))
        other = "dev" if self.status.mode == "real" else "real"
        background = [q for q in self.queues.values() if q.mode == other]
        counts = (
            sum(q.active is not None for q in background),
            sum(r.state == "pending" and r.mode == other for r in self.records),
            sum(
                q.pause_reason is not None or self.needs_credentials for q in background
            ),
        )
        if any(counts):
            name = "DEV" if other == "dev" else "REAL"
            summary = f" | {name} background: {counts[0]} active, {counts[1]} pending, {counts[2]} paused"
            if cell_width(fragments) + len(summary) + 23 > width:
                summary = f" | {name} bg {counts[0]}/{counts[1]}/{counts[2]}"
            fragments.append(("", summary))
        clock = self.clock.label()
        fragments.append(
            (
                "",
                " " * max(1, width - cell_width(fragments) - get_cwidth(clock)) + clock,
            )
        )
        rows = []
        for state in self.queues.values():
            if state.mode != self.status.mode:
                continue
            name = state.name
            active = state.active
            band = {"uplink": "sband", "downlink": "xband"}.get(name)
            link = (
                list(self.predictions.band_fragments(band, width)[:2])
                if band
                else list(
                    status_fragments(
                        self.status.mode, self.status.connection, include_mode=False
                    )
                )
            )
            pending = sum(
                r.state == "pending" and r.queue_name == name and r.mode == state.mode
                for r in self.records
            )
            operation = f"#{active.id}" if active else "—"
            rows.append(
                (
                    [link, [("", f"≡ {pending}")], [("", f"▶ {operation} {name}")], []],
                    band,
                    state,
                )
            )
        # Reserve the same slots whether queues are idle, active or paused.
        # Only resizing the terminal changes column boundaries.
        widths = (
            [10, 8, 24, 32]
            if width >= 120
            else (
                [10, 6, 18, 16]
                if width >= 80
                else (
                    [10, 5, 16, 12] if width >= 60 else [10, 5, max(3, width - 32), 8]
                )
            )
        )
        detail_width = widths[3]

        def fit(cell, budget, *, pad=True):
            if budget <= 0:
                return []
            result = list(cell)
            if cell_width(result) > budget:
                result = []
                used = 0
                for style, text in cell:
                    clipped = ""
                    for char in text:
                        size = get_cwidth(char)
                        if used + size > budget - 1:
                            break
                        clipped += char
                        used += size
                    if clipped:
                        result.append((style, clipped))
                    if len(clipped) != len(text):
                        break
                result.append(("", "…"))
            if pad:
                result.append(("", " " * max(0, budget - cell_width(result))))
            return result

        for cells, _, state in rows:
            active = state.active
            if active and active.transfer:
                cells[3].extend(
                    transfer_fragments(
                        active.transfer, detail_width, tick=int(time.monotonic() * 4)
                    )
                )
            elif active and active.context and active.context.waiting:
                cells[3].append(("", "waiting link"))
            pause = "authentication" if self.needs_credentials else state.pause_reason
            if pause:
                cells[3].append(
                    (
                        "ansiyellow",
                        (" " if cells[3] else "") + f"⏸ {pause}",
                    )
                )
        available = max(0, width - sum(widths) - 12)
        for cells, band, _ in rows:
            fragments.append(("", "\n"))
            row = []
            for column, budget in enumerate(widths):
                if column:
                    row.append(("", " | "))
                row.extend(fit(cells[column], budget))
            if band and available >= 16:
                forecast = list(
                    self.predictions.band_fragments(band, max(256, available + 7))[2:]
                )
                if forecast:
                    style, text = forecast[0]
                    forecast[0] = (style, text.lstrip())
                row.append(("", " | "))
                row.extend(fit(forecast, available, pad=False))
            # Tiny terminals retain the leading state without wrapping rows.
            fragments.extend(fit(row, max(0, width), pad=False))
        return fragments

    def transfer_update(self, snapshot: TransferProgress, record=None) -> None:
        record = record or self.active
        if record is None or record.state != "active":
            return
        previous = record.transfer
        record.transfer = snapshot
        if previous is None or previous.phase != snapshot.phase:
            self.invalidate()
        if self.progress_timer is None:
            self.progress_timer = asyncio.get_running_loop().call_later(
                0.25, self.refresh_transfer
            )

    def refresh_transfer(self):
        self.progress_timer = None
        if any(q.active and q.active.transfer for q in self.queues.values()):
            self.invalidate()
            self.progress_timer = asyncio.get_running_loop().call_later(
                0.25, self.refresh_transfer
            )

    def toggle_mode(self):
        return self.set_mode("dev" if self.status.mode == "real" else "real")

    def mode_command(self, words):
        if words in (["--help"], ["-h"]):
            self.output(
                "Usage: mode [real|dev] — show or set the mode for subsequent operations."
            )
            return
        if len(words) > 1 or (words and words[0] not in {"real", "dev"}):
            raise ValueError("Usage: mode [real|dev]")
        if words:
            self.set_mode(words[0])
        self.output(
            "Selected mode: " + ("DEV" if self.status.mode == "dev" else "REAL") + "."
        )

    def set_mode(self, mode):
        if mode not in {"dev", "real"}:
            raise ValueError("Usage: mode [real|dev]")
        self.status.mode = self.options.mode = mode
        self.session_options["mode"] = mode
        self.notify()
        return mode

    def submit(self, args):
        args = capture_inputs(args)
        direction = getattr(args, "storage_command", None)
        queue_name = (
            direction
            if args.command == "storage" and direction in {"uplink", "downlink"}
            else "commands"
        )
        record = QueuedCommand(
            len(self.records) + 1, args, mode=self.status.mode, queue_name=queue_name
        )
        self.records.append(record)
        if self.activity is not None:
            operation = self.activity.start(
                args, mode=record.mode, source="interactive"
            )
            if operation is not None:
                self.activity_records[record.id] = (record, operation)
        self.acceptance(
            f"#{record.id} [{record.mode} {record.queue_name}] {record.args.command} queued"
        )
        self.notify()
        return record

    def control(self, words):
        if words and words[0] in {"list", "pause", "resume", "clear"}:
            action = words[0]
            parser = argparse.ArgumentParser(prog="queue " + action, add_help=False)
            parser.add_argument(
                "target", nargs="?", choices=("commands", "uplink", "downlink")
            )
            parser.add_argument(
                "--mode",
                choices=("dev", "real", "all"),
                default="all" if action == "list" else self.status.mode,
            )
            try:
                selection = parser.parse_args(words[1:])
            except SystemExit:
                raise ValueError(
                    "Queue target must be commands, uplink, or downlink; --mode dev|real|all."
                ) from None
            mode = selection.mode
            targets = [
                q
                for q in self.queues.values()
                if (mode == "all" or q.mode == mode)
                and (selection.target is None or q.name == selection.target)
            ]
            keys = {(q.mode, q.name) for q in targets}
            if action == "resume" and self.needs_credentials:
                raise ValueError("Correct credentials with login before resuming.")
            if action == "list":
                records = [r for r in self.records if (r.mode, r.queue_name) in keys]
                for record in records:
                    self.output(
                        f"#{record.id} {record.state} [{record.queue_name} {record.mode}]: {record.args.command}"
                        + (f" — {record.error}" if record.error else "")
                    )
                    if record.result is not None:
                        self.output(
                            f"#{record.id} result: "
                            + json.dumps(record.result, default=str)
                        )
                if not records:
                    self.output("Queue is empty.")
            elif action == "clear":
                for record in self.pending:
                    if (record.mode, record.queue_name) in keys:
                        record.state = "canceled"
            else:
                for state in targets:
                    if action == "pause":
                        state.pause_reason = state.pause_reason or "user"
                    else:
                        state.pause_reason = None
            self.notify()
            return
        if len(words) == 2 and words[0] == "cancel":
            try:
                record = next(r for r in self.records if r.id == int(words[1]))
            except (ValueError, StopIteration):
                raise ValueError("Unknown command ID.") from None
            if record.state == "active":
                if record.context.command_canceled:
                    raise ValueError("Cancellation is already in progress.")
                context = (
                    self.transport.operation(record.context)
                    if record.context
                    else nullcontext()
                )
                with context:
                    safe = self.transport.cancel_before_dispatch()
                if not safe:
                    raise ValueError(
                        "Cancellation refused: a service request may already have been dispatched; "
                        "the command must finish or resolve its outcome."
                    )
                # Leave activity active until the ticket cancellation resolves.
                self.queues[(record.mode, record.queue_name)].task.cancel()
            elif record.state == "pending":
                record.state = "canceled"
            else:
                raise ValueError(
                    "Only pending or undispatched active commands can be canceled."
                )
        else:
            raise ValueError("Use queue list|pause|resume|cancel ID|clear, or login.")
        self.notify()

    def begin_login(self):
        if self.active is not None:
            raise ValueError(
                "Wait for all active operations to finish or safely cancel them before login."
            )
        self.login_pending = True
        self.notify()

    async def update_credentials(self, password):
        # begin_login prevents new dispatch before any existing sessions are closed.
        async with self._session_lock:
            await self.sessions.aclose()
            self.clients = None
            self.mode_clients.clear()
            self.password = password
            self.needs_credentials = False
            self.authentication = "not authenticated"
            for state in self.queues.values():
                if state.pause_reason is None:
                    state.pause_reason = "credentials updated"
        self.output(
            "Credentials updated. Use queue resume to dispatch in the selected mode."
        )

    async def run(self):
        tasks = [
            asyncio.create_task(self._run_queue(state))
            for state in self.queues.values()
        ]
        tasks.extend(
            [
                asyncio.create_task(self.predictions.run()),
                asyncio.create_task(self.clock.run()),
            ]
        )
        try:
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await self.sessions.aclose()
            self.password = None

    async def _run_queue(self, state):
        from omnicloud_cli.gsm_connection import OperationContext

        try:
            while True:
                state.changed.clear()
                dispatchable = [
                    record
                    for record in self.pending
                    if record.queue_name == state.name and record.mode == state.mode
                ]
                if (
                    state.pause_reason
                    or self.login_pending
                    or self.needs_credentials
                    or not dispatchable
                ):
                    await state.changed.wait()
                    continue
                record = dispatchable[0]
                state.active = record
                record.state = "active"
                record.error = None
                record.context = OperationContext(
                    record.mode, getattr(self.transport, "wait_timeout", None)
                )
                self.notify()

                async def execute_operation(record=record):
                    scope = (
                        self.transport.operation(record.context)
                        if self.transport
                        else nullcontext()
                    )
                    with scope:
                        await self.execute(record)

                state.task = asyncio.create_task(execute_operation())
                try:
                    await state.task
                    # Ticket cleanup can turn task cancellation into a recorded
                    # unknown outcome. A shutdown must still stop the worker.
                    if asyncio.current_task().cancelling():
                        raise asyncio.CancelledError
                except asyncio.CancelledError as error:
                    if (
                        not record.context.command_canceled
                        or asyncio.current_task().cancelling()
                    ):
                        raise
                    record.state = "canceled"
                    if isinstance(error, TransferCanceled):
                        self.output(
                            f"#{record.id} Ground confirmed cancellation before onboard preparation."
                        )
                    else:
                        self.output(
                            f"#{record.id} canceled before service dispatch. "
                            "Local waiting stopped; any token issuance is not undone."
                        )
                finally:
                    state.task = None
                    state.active = None
                    self.notify()
        finally:
            state.active = None

    async def execute(self, record):
        from omnicloud_cli import command_line as cli

        state = self.queues[(record.mode, record.queue_name)]
        authenticating = self.clients is None
        try:
            async with self._session_lock:
                if self.needs_credentials:
                    raise AuthenticationError(
                        "Credentials require explicit correction."
                    )
                if record.mode not in self.mode_clients:
                    self.authentication = "authenticating"
                    self.notify()
                    extra = {"shared_clients": self.clients} if self.clients else {}
                    pair = await self.sessions.enter_async_context(
                        cli._session(
                            self.options.username,
                            self.options.tenant,
                            password=self.password,
                            **{**self.session_options, "mode": record.mode},
                            **extra,
                        )
                    )
                    self.mode_clients[record.mode] = pair
                    self.clients = pair
                    self.authentication = "authenticated"
            authenticating = False
            client, billing = self.mode_clients[record.mode]
            result = await cli._execute(
                client,
                record.args,
                billing_client=billing,
                transfer_progress=lambda snapshot: self.transfer_update(
                    snapshot, record
                ),
                progress=lambda message: self.output(f"#{record.id}: {message}"),
            )
            record.result = result
            record.state = "completed"
            if self.render is None:
                self.output(
                    f"#{record.id} [{record.mode} {record.queue_name}] completed:"
                )
            cli._remember_run_ids(
                result, self.known_run_ids, tenant=self.options.tenant
            )
            cli._remember_build_ids(
                result, self.known_build_ids, tenant=self.options.tenant
            )
            import_completion.remember(
                record.args,
                result,
                getattr(self.options, "gsm_url", None),
                getattr(client, "access_token", None),
            )
            if self.render is not None:
                self.render(record)
            else:
                render_record(record, cli.console)
            if (
                cli._is_wait_command(record.args)
                and isinstance(result, dict)
                and result.get("phase") in {"Failed", "Canceled"}
            ):
                raise RuntimeError(
                    "Remote operation finished with phase " + result["phase"]
                )
        except asyncio.CancelledError:
            if not record.context.command_canceled:
                raise
            if authenticating and self.clients is None:
                self.authentication = "not authenticated"
            raise
        except DevModeForbiddenError as error:
            if authenticating:
                self.authentication = "not authenticated"
                self.clients = None
            record.error = str(error)
            if error.retry_safe:
                record.error += (
                    f" #{record.id} retains its captured DEV mode. Cancel it and submit"
                    " again in REAL, or resume after DEV is enabled."
                )
            record.state = "pending" if error.retry_safe else "unknown"
            state.pause_reason = (
                "DEV unavailable" if error.retry_safe else "unknown outcome"
            )
            self.output(
                f"#{record.id} [{record.mode} {record.queue_name}] {record.state}: {record.error}"
            )
        except (
            AuthenticationError,
            ValueError,
            RuntimeError,
            httpx.HTTPError,
            OSError,
        ) as error:
            cause = (
                error.__cause__ if isinstance(error, TransferOutcomeUnknown) else error
            )
            auth_error = isinstance(cause, AuthenticationError) or (
                isinstance(cause, httpx.HTTPStatusError)
                and (
                    cause.response.status_code == 401
                    or (
                        (
                            "/keycloak/" in cause.request.url.path
                            or cause.request.url.path == "/gsm/auth/token"
                        )
                        and cause.response.status_code in (400, 403)
                    )
                )
            )
            unknown = has_unknown_outcome(error)
            if authenticating:
                self.authentication = "not authenticated"
                record.error = "Authentication could not complete."
            elif auth_error:
                record.error = (
                    "Authentication failed. Use login and resume to sign in again."
                )
                if unknown:
                    record.error += " Inspect the remote outcome before resuming."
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
                self.clients = None
                self.mode_clients.clear()
            if unknown or (
                not auth_error
                and getattr(self.options, "error_policy", "continue") == "fail"
            ):
                state.pause_reason = "unknown outcome" if unknown else "command failed"
            self.output(
                f"#{record.id} [{record.mode} {record.queue_name}] {record.state}: {record.error}"
            )
        finally:
            record.transfer = None
            state.active = None
            self.notify()

    async def close(self, worker):
        for state in self.queues.values():
            record = state.active
            if record and record.state == "active":
                record.state = (
                    "unknown"
                    if (record.context and record.context.service_started)
                    or (record.mode == "real" and record.transfer is not None)
                    else "canceled"
                )
                self.output(
                    f"#{record.id} {record.state} during shutdown; inspect remote work before resubmitting."
                )
        for record in self.pending:
            record.state = "canceled"
        self.publish_activity()
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        if self.progress_timer is not None:
            self.progress_timer.cancel()
            self.progress_timer = None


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
            queue.known_run_ids,
            queue.known_build_ids,
            queue_controls=True,
            import_hints=queue.import_hints,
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
                    elif words == ["login"]:
                        queue.begin_login()
                        try:
                            await queue.update_credentials(None)
                        finally:
                            queue.login_pending = False
                            queue.notify()
                    elif words[0] == "mode":
                        queue.mode_command(words[1:])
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
                        if command.command == "dashboard":
                            cli._open_dashboard(
                                options.gsm_url, getattr(options, "dashboard_path", None)
                            )
                        elif command.command == "docs":
                            cli._open_browser(cli._DOCS_URL)
                        elif command.command == "telemetry":
                            await cli._run_telemetry(
                                options,
                                command,
                                password=queue.password,
                                authenticator=getattr(
                                    queue.clients[0], "_ground_auth", None
                                )
                                if queue.clients
                                else None,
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
