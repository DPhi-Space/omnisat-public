# PYTHON_ARGCOMPLETE_OK
import argparse
import asyncio
import json
import os
import re
import readline
import shlex
import signal
import socket
import ssl
import sys
import time
import webbrowser
from collections.abc import Callable, Iterator
from contextlib import asynccontextmanager, contextmanager, nullcontext
from datetime import datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

import argcomplete
import httpx
import yaml
from argcomplete.completers import FilesCompleter, SuppressCompleter
from argcomplete.lexers import split_line
from prompt_toolkit import PromptSession
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.tree import Tree

from omnicloud_cli import exec_session, import_completion
from omnicloud_cli.billing_manager import BillingManagerClient
from omnicloud_cli.control_display import render_control
from omnicloud_cli.customer_controller import CustomerControllerClient
from omnicloud_cli.gsm_connection import (
    BorrowedTransport,
    GSMStatus,
    GSMTransport,
    has_unknown_outcome,
)
from omnicloud_cli.presentation import OutputConsole
from omnicloud_cli.public_login import GROUND, PublicLogin
from omnicloud_cli.status_display import (
    MODE_COLORS,
    TERMINAL_STYLE,
    mode_text,
    prompt_fragments,
)
from omnicloud_cli.support import VERSION_HEADER, diagnostic, ground_request_id
from omnicloud_cli.tls import PLATFORM_CA_PATHS as _PLATFORM_CA_PATHS
from omnicloud_cli.tls import tls_context
from omnicloud_cli.transfer_progress import TransferCallback
from omnicloud_cli.upstream_notice import show_upstream_notice

console = OutputConsole()
_DEVKIT_GROUND = "https://ground-devkit-01.public.dphispace.com"
_DEFAULT_CONTROLLER_URL = "https://api.dphi.space/customer-controller"
_DEFAULT_DOWNLINK_URL = "https://api.dphi.space/downlink"
_DEFAULT_BILLING_MANAGER_URL = "https://api.dphi.space/billing-manager"
_DEFAULT_KEYCLOAK_URL = "https://keycloak.dphi.space"
_BOLD = "\033[1m"
_RESET = "\033[0m"

_COMPONENT_COLORS = ("cyan", "magenta", "green", "yellow", "blue", "red")
_COMMANDS = (
    "dashboard",
    "docs",
    "telemetry",
    "billing",
    "bl",
    "storage",
    "s",
    "workload",
    "w",
    "wl",
    "run",
    "r",
    "build",
    "b",
    "image",
    "i",
    "clear",
    "c",
    "help",
    "h",
    "quit",
    "q",
)
_BILLING_DECIMAL_FIELDS = frozenset(
    {
        "capacityLimit",
        "cpuCores",
        "elapsedHours",
        "memoryGib",
        "effectiveLimit",
        "includedQuantity",
        "includedUsedQuantity",
        "initialIncludedQuantity",
        "observedQuantity",
        "overageQuantity",
        "overageLimitQuantity",
        "initialOverageLimitQuantity",
        "remainingOverageQuantity",
        "provisionedGib",
        "prorationFactor",
        "quantity",
        "quantityDelta",
        "remaining",
        "remainingIncludedQuantity",
        "remainingSeconds",
        "totalSeconds",
    }
)
_BILLING_USAGE_COLUMNS = (
    "meter",
    "resourceClass",
    "unit",
    "includedQuantity",
    "observedQuantity",
    "remainingIncludedQuantity",
)
_BILLING_OVERAGE_COLUMNS = (
    "meter",
    "resourceClass",
    "unit",
    "overageQuantity",
    "overageLimitQuantity",
    "remainingOverageQuantity",
)
_BILLING_USAGE_LABELS = {
    "includedQuantity": "Included",
    "observedQuantity": "Observed",
    "remainingIncludedQuantity": "Remaining Included",
}
_BILLING_OVERAGE_LABELS = {
    "overageQuantity": "Overage",
    "overageLimitQuantity": "Allowance",
    "remainingOverageQuantity": "Remaining Overage",
}
_BILLING_RESERVATION_PHASES = ("active", "released", "release_missing")
_BILLING_COMPUTE_RESERVATION_COLUMNS = (
    "reservationId",
    "sourceKind",
    "sourceId",
    "component",
    "status",
    "cpuCores",
    "memoryGib",
    "gpuAccesses",
    "roundedDurationMinutes",
    "uncertain",
    "lastConfirmedAt",
    "estimatedThroughAt",
)
_BILLING_STORAGE_RESERVATION_COLUMNS = (
    "reservationId",
    "volumeName",
    "status",
    "provisionedGib",
    "elapsedHours",
    "observedQuantity",
    "provisionedAt",
    "lastObservedAt",
    "releasedAt",
)
_BILLING_COMPUTE_RESERVATION_LABELS = {
    "roundedDurationMinutes": "Duration\n(min)",
    "gpuAccesses": "GPU\nAccesses",
    "cpuCores": "CPU\nCores",
    "memoryGib": "Memory\nGiB",
}
_RUN_PHASES = (
    "Pending",
    "Running",
    "Failing",
    "Completing",
    "Succeeded",
    "Failed",
    "Canceling",
    "Canceled",
    "Unknown",
)
_BUILD_PHASES = (
    "Pending",
    "Running",
    "Canceling",
    "Succeeded",
    "Failed",
    "Canceled",
    "Unknown",
)
_COMPONENT_PHASES = (
    "Pending",
    "Running",
    "Failing",
    "Succeeded",
    "Failed",
    "Canceling",
    "Canceled",
    "Unknown",
)
_TERMINAL_PHASES = frozenset({"Succeeded", "Failed", "Canceled"})
_RESOURCES = frozenset(
    {
        "billing",
        "bl",
        "storage",
        "s",
        "workload",
        "wl",
        "run",
        "r",
        "build",
        "b",
        "image",
        "i",
    }
)
_ACTIONS_REQUIRING_ARGUMENTS = frozenset(
    {
        ("storage", "uplink"),
        ("storage", "downlink"),
        ("storage", "files"),
        ("run", "create"),
        ("run", "get"),
        ("run", "logs"),
        ("run", "exec"),
        ("run", "cancel"),
        ("run", "wait"),
        ("build", "create"),
        ("build", "get"),
        ("build", "logs"),
        ("build", "cancel"),
        ("build", "wait"),
    }
)
_ACTIONS_REQUIRING_ARGUMENTS |= {
    (resource, action)
    for resource in ("workload", "wl")
    for action in ("get", "create", "update", "start")
}
_ACTIONS_REQUIRING_ARGUMENTS |= {
    ("r", action) for action in ("create", "get", "logs", "exec", "cancel", "wait")
}
_ACTIONS_REQUIRING_ARGUMENTS |= {
    ("b", action) for action in ("create", "get", "logs", "cancel", "wait")
}
_ACTIONS_REQUIRING_ARGUMENTS |= {
    (resource, action)
    for resource in ("storage", "s")
    for action in ("create", "get", "delete", "files", "uplink", "downlink")
}


def _setting(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _tls_context(insecure: bool) -> ssl.SSLContext:
    return tls_context(insecure, platform_paths=_PLATFORM_CA_PATHS)


def _keycloak_token_url() -> str:
    keycloak_url = os.environ.get("KEYCLOAK_URL", _DEFAULT_KEYCLOAK_URL).rstrip("/")
    realm = _setting("KEYCLOAK_REALM", "omnisat")
    return _setting(
        "KEYCLOAK_TOKEN_URL",
        f"{keycloak_url}/realms/{realm}/protocol/openid-connect/token",
    )


def _format_error(error: Exception) -> str:
    message = str(error) or "<no details>"
    context: list[str] = []
    if isinstance(error, httpx.HTTPStatusError):
        try:
            response_text = error.response.text
        except httpx.ResponseNotRead:
            # A closed or unread stream may have no body available for diagnostics.
            response_text = ""
        try:
            payload = json.loads(response_text)
        except ValueError:
            payload = None
        detail = payload.get("detail") if isinstance(payload, dict) else None
        if isinstance(detail, str):
            message = detail
        elif isinstance(detail, list):
            details = []
            for item in detail:
                if not isinstance(item, dict):
                    continue
                location = item.get("loc")
                item_message = item.get("msg")
                if not isinstance(item_message, str):
                    continue
                path = ".".join(
                    str(part) for part in (location or []) if part != "body"
                )
                details.append(f"{path}: {item_message}" if path else item_message)
            if details:
                message = "; ".join(details)
        elif response_text:
            message = response_text
        context = [
            f"Request: {error.request.method} {error.request.url}",
            f"Response: {error.response.status_code} {error.response.reason_phrase}",
        ]
        if isinstance(payload, dict):
            if error_code := payload.get("error_code"):
                context.append(f"Error code: {error_code}")
        correlation_id = (
            payload.get("correlation_id") if isinstance(payload, dict) else None
        ) or error.response.headers.get("x-correlation-id")
        if correlation_id:
            context.append(f"Correlation ID: {correlation_id}")
    request_id = (
        ground_request_id(error.response)
        if isinstance(error, httpx.HTTPStatusError)
        else getattr(error, "ground_request_id", None)
    )
    if request_id:
        context.append(f"GSM request ID: {request_id}")
    elif reason := getattr(error, "ground_diagnostic", None) or diagnostic(error):
        context.append(f"Local diagnostic: {reason}")
    summary = f"Error [{type(error).__name__}]: {message}"
    return "\n".join([summary, *context])


def _bounded_int(minimum: int, maximum: int):
    def parse(value: str) -> int:
        try:
            number = int(value)
        except ValueError as error:
            raise argparse.ArgumentTypeError(
                f"must be an integer from {minimum} to {maximum}"
            ) from error
        if not minimum <= number <= maximum:
            raise argparse.ArgumentTypeError(f"must be between {minimum} and {maximum}")
        return number

    return parse


def _positive_float(value: str) -> float:
    try:
        number = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be a positive number") from error
    if number <= 0:
        raise argparse.ArgumentTypeError("must be a positive number")
    return number


def _interactive_help_arguments(words: list[str]) -> list[str] | None:
    if _canonical_help_arguments(_canonical_words(words)):
        return [*words[:-1], "--help"] if words[-1] == "help" else [*words, "--help"]
    return None


def _canonical_help_arguments(words: list[str]) -> list[str] | None:
    if words[:1] in (["billing"], ["bl"]):
        if 2 <= len(words) <= 4 and words[-1] == "help":
            return [*words[:-1], "--help"]
        if len(words) == 2 and words[1] in {"control", "statement"}:
            return [*words, "--help"]
        if len(words) == 3 and words[1:] == ["statement", "get"]:
            return [*words, "--help"]
    if len(words) == 1 and words[0] in _RESOURCES:
        return [words[0], "--help"]
    if len(words) == 2 and words[0] in _RESOURCES:
        if words[1] == "help":
            return [words[0], "--help"]
        if (words[0], words[1]) in _ACTIONS_REQUIRING_ARGUMENTS:
            return [words[0], words[1], "--help"]
    return None


def _add_yaml_argument(
    parser: argparse.ArgumentParser, name: str, *, metavar: str, help: str
) -> None:
    action = parser.add_argument(name, type=Path, metavar=metavar, help=help)
    action.completer = FilesCompleter(allowednames=("yaml", "yml"))


def _id_cache_path() -> Path:
    cache_home = os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache")
    return Path(cache_home) / "omnicloud-cli" / "ids.json"


def _cached_ids(tenant: str | None, kind: str) -> list[str]:
    if not tenant:
        return []
    try:
        payload = json.loads(_id_cache_path().read_text())
    except (OSError, ValueError):
        return []
    tenant_cache = payload.get(tenant) if isinstance(payload, dict) else None
    if not isinstance(tenant_cache, dict):
        return []
    ids = tenant_cache.get(f"{kind}Ids", [])
    return (
        [item for item in ids if isinstance(item, str)] if isinstance(ids, list) else []
    )


def _cache_ids(tenant: str | None, kind: str, ids: set[str]) -> None:
    if not tenant or not ids:
        return
    path = _id_cache_path()
    try:
        payload = json.loads(path.read_text())
    except (OSError, ValueError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    tenant_cache = payload.setdefault(tenant, {})
    if not isinstance(tenant_cache, dict):
        tenant_cache = {}
        payload[tenant] = tenant_cache
    existing = tenant_cache.get(f"{kind}Ids", [])
    if not isinstance(existing, list):
        existing = []
    tenant_cache[f"{kind}Ids"] = sorted(
        {item for item in existing if isinstance(item, str)} | ids
    )[-100:]
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(json.dumps(payload))
        temporary.replace(path)
    except OSError:
        try:
            temporary.unlink()
        except OSError:
            pass


def _cached_id_completer(kind: str):
    def complete(
        prefix: str, *, parsed_args: argparse.Namespace, **_: object
    ) -> list[str]:
        return [
            item
            for item in _cached_ids(getattr(parsed_args, "tenant", None), kind)
            if item.startswith(prefix)
        ]

    return complete


def _cached_resource_id_completer(
    prefix: str, *, parsed_args: argparse.Namespace, **_: object
) -> list[str]:
    resource = getattr(parsed_args, "resource", None)
    return (
        [
            item
            for item in _cached_ids(getattr(parsed_args, "tenant", None), resource)
            if item.startswith(prefix)
        ]
        if resource in {"run", "build"}
        else []
    )


def _import_shell_completer(*, archive: bool = False):
    def complete(
        prefix: str, *, parsed_args: argparse.Namespace, **_: object
    ) -> list[str]:
        selected = getattr(parsed_args, "spacecraft", None)
        if selected and selected not in _SPACECRAFT_ENDPOINTS:
            return []  # Never fall back to another spacecraft's cached identifiers.
        endpoint = _SPACECRAFT_ENDPOINTS.get(selected) or getattr(
            parsed_args, "gsm_url", None
        )
        if endpoint is None:
            explicit = getattr(parsed_args, "config", None)
            config_path = (
                Path(explicit).expanduser()
                if explicit
                else Path(os.getenv("XDG_CONFIG_HOME", Path.home() / ".config"))
                / "omnisat/config.json"
            )
            config = import_completion.read_json(config_path)
            endpoint = config.get("endpoint") or config.get("gsm_url") or GROUND
            if endpoint == "https://ground.dphispace.com":
                endpoint = GROUND
        endpoint = endpoint if isinstance(endpoint, str) else None
        data = import_completion.hints(endpoint, import_completion.current_identity())
        words = (
            [parsed_args.volume_or_action]
            if archive and parsed_args.volume_or_action
            else []
        )
        return [
            value
            for value, _ in import_completion.candidates(
                words, prefix, data, _BUILD_PHASES
            )
        ]

    return complete


def _completion_suffix(suffix: str, quote: str) -> str:
    if quote == "'":
        return suffix.replace("'", "'\\''") + "'"
    if quote == '"':
        return suffix.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return shlex.quote(suffix) if suffix else ""


def _import_prompt_candidates(line: str, data: dict):
    quote, prefix, _, words, _ = split_line(line)
    canonical = _canonical_words(words[:2])
    if canonical != ["image", "import"]:
        return None
    return (
        quote,
        prefix,
        import_completion.candidates(words[2:], prefix, data, _BUILD_PHASES),
    )


def _alias_parser(
    parsers: argparse._SubParsersAction,
    name: str,
    *,
    aliases: list[str] | None = None,
    help: str,
) -> argparse.ArgumentParser:
    shorthand = {"billing": "bl", "workload": "w", "logs": "lo", "cancel": "ca"}.get(
        name, name[0]
    )
    aliases = list(dict.fromkeys([*(aliases or []), shorthand]))
    parser = parsers.add_parser(name, aliases=aliases, help=help)
    parser.set_defaults(**{parsers.dest: name})
    return parser


def _subcommands(parser: argparse.ArgumentParser) -> argparse._SubParsersAction | None:
    return next(
        (
            action
            for action in parser._actions
            if isinstance(action, argparse._SubParsersAction)
        ),
        None,
    )


def _canonical_words(words: list[str]) -> list[str]:
    parser = _command_parser()
    canonical = list(words)
    for index, word in enumerate(words):
        actions = _subcommands(parser)
        if actions is None or word not in actions.choices:
            break
        parser = actions.choices[word]
        canonical[index] = next(
            name for name, choice in actions.choices.items() if choice is parser
        )
    return canonical


def _command_completions(line: str, text: str) -> list[str] | None:
    words = line.split()
    completed = words if line.endswith(" ") else words[:-1]
    parser = _command_parser()
    for word in completed:
        actions = _subcommands(parser)
        if actions is None or word not in actions.choices:
            return None
        parser = actions.choices[word]
    actions = _subcommands(parser)
    if actions is None:
        return None
    return [name for name in actions.choices if name.startswith(text)]


def _add_command_parsers(
    parser: argparse.ArgumentParser, *, required: bool, foreground: bool = True
) -> argparse._SubParsersAction:
    commands = parser.add_subparsers(
        dest="command",
        required=required,
        title="commands",
        metavar="COMMAND",
    )
    commands.add_parser(
        "dashboard", help="Open the spacecraft dashboard in your browser"
    )
    commands.add_parser("docs", help="Open the OmniSat documentation in your browser")
    telemetry = _alias_parser(
        commands, "telemetry", help="Read ground telemetry through GSM"
    )
    telemetry_commands = telemetry.add_subparsers(
        dest="telemetry_command", required=True
    )
    for name, description in (
        ("orbit", "Read current simulated position and velocity"),
        ("stations", "Read the simulated ground station catalogue"),
        ("links", "Read current communication link observations"),
    ):
        resource = telemetry_commands.add_parser(name, help=description)
        if name == "stations":
            resource.set_defaults(watch=False)
        else:
            resource.add_argument(
                "--watch", action="store_true", help="Update until Ctrl+C"
            )
        resource.add_argument(
            "--json",
            action="store_true",
            default=argparse.SUPPRESS,
            help="Print a JSON snapshot"
            if name == "stations"
            else "Print a JSON snapshot or JSON lines in watch mode",
        )
    watch = telemetry_commands.add_parser(
        "watch", help="Stream orbit and links together as JSON lines"
    )
    watch.set_defaults(watch=True)
    watch.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Output JSON lines (the only supported format)",
    )
    storage = _alias_parser(
        commands, "storage", aliases=["s"], help="Manage tenant storage"
    )
    storage.set_defaults(command="storage")
    storage_commands = storage.add_subparsers(
        dest="storage_command", required=True, metavar="ACTION"
    )
    storage_create = storage_commands.add_parser(
        "create", help="Create a Storage Volume without waiting for provisioning"
    )
    storage_create.add_argument("name", metavar="NAME", help="Storage Volume name")
    storage_create.add_argument(
        "size", metavar="SIZE", help="Requested Kubernetes quantity, for example 1Gi"
    )
    storage_get = storage_commands.add_parser("get", help="Inspect a Storage Volume")
    storage_get.add_argument("name", metavar="NAME", help="Storage Volume name")
    storage_list = _alias_parser(
        storage_commands,
        "list",
        help="List tenant Storage Volumes in all lifecycle phases",
    )
    storage_list.add_argument(
        "--limit",
        type=_bounded_int(1, 10),
        metavar="1..10",
        help="Page size (default: 10)",
    )
    storage_list.add_argument(
        "--cursor", metavar="CURSOR", help="Opaque cursor from the previous page"
    )
    storage_commands.add_parser(
        "summary", help="Show requested allocation, quota use, and limits"
    )
    storage_delete = storage_commands.add_parser(
        "delete", help="Permanently delete a customer-managed Storage Volume"
    )
    storage_delete.add_argument("name", metavar="NAME", help="Storage Volume name")
    storage_delete.add_argument(
        "--yes",
        action="store_true",
        help="Skip permanent-deletion confirmation; required for automation",
    )
    files = _alias_parser(
        storage_commands, "files", help="List files in tenant storage"
    )
    files.add_argument("pvc_name", metavar="PVC", help="Storage volume to inspect")
    files.add_argument(
        "path", nargs="?", metavar="PATH", help="Optional path within the volume"
    )
    files.add_argument(
        "--depth",
        type=_bounded_int(0, 32),
        default=3,
        metavar="0..32",
        help="Maximum traversal depth (default: 3)",
    )
    traversal = files.add_mutually_exclusive_group()
    traversal.add_argument(
        "--breadth-first",
        dest="breadth_first",
        action="store_true",
        help="Traverse directories breadth-first (default)",
    )
    traversal.add_argument(
        "--depth-first",
        dest="breadth_first",
        action="store_false",
        help="Traverse directories depth-first",
    )
    files.set_defaults(breadth_first=True)
    uplink = _alias_parser(
        storage_commands, "uplink", help="Uplink a file to tenant storage"
    )
    uplink.add_argument("pvc_name", metavar="PVC", help="Destination PVC name")
    local_path = uplink.add_argument(
        "local_path", type=Path, metavar="LOCAL-PATH", help="Local file to uplink"
    )
    local_path.completer = FilesCompleter()
    uplink.add_argument(
        "remote_path", metavar="REMOTE-PATH", help="Destination path in the PVC"
    )
    downlink = _alias_parser(
        storage_commands,
        "downlink",
        help="Downlink a file or directory from tenant storage",
    )
    downlink.add_argument("pvc_name", metavar="PVC", help="Source PVC name")
    downlink.add_argument(
        "remote_path", metavar="REMOTE-PATH", help="Source path in the PVC"
    )
    local_path = downlink.add_argument(
        "local_path", type=Path, metavar="LOCAL-PATH", help="Local destination path"
    )
    local_path.completer = FilesCompleter()
    leaf_parsers = list(storage_commands.choices.values())
    workload = _alias_parser(
        commands, "workload", aliases=["wl"], help="Manage Workloads"
    )
    workload_actions = workload.add_subparsers(
        dest="workload_action", required=True, metavar="ACTION"
    )
    definition_list = _alias_parser(workload_actions, "list", help="List Workloads")
    definition_list.set_defaults(command="list")
    definition_get = _alias_parser(workload_actions, "get", help="Inspect one Workload")
    definition_get.set_defaults(command="get")
    definition_get.add_argument(
        "definition_name", metavar="WORKLOAD-NAME", help="Workload to inspect"
    )
    definition_create = _alias_parser(
        workload_actions, "create", help="Create a Workload and accept its first Run"
    )
    definition_create.set_defaults(command="create")
    definition_create.add_argument(
        "definition_name", metavar="WORKLOAD-NAME", help="Name for the Workload"
    )
    _add_yaml_argument(
        definition_create,
        "workload",
        metavar="WORKLOAD-YAML",
        help="YAML file containing a top-level spec",
    )
    definition_create.add_argument(
        "--idempotency-key", metavar="KEY", help="Retry key; generated when omitted"
    )
    definition_update = _alias_parser(
        workload_actions, "update", help="Replace a Workload specification"
    )
    definition_update.set_defaults(command="update")
    definition_update.add_argument(
        "definition_name", metavar="WORKLOAD-NAME", help="Workload to replace"
    )
    _add_yaml_argument(
        definition_update,
        "workload",
        metavar="WORKLOAD-YAML",
        help="YAML file containing a top-level spec",
    )
    definition_delete = _alias_parser(
        workload_actions, "delete", help="Delete a saved Workload Definition; keep existing Runs"
    )
    definition_delete.set_defaults(command="delete-definition")
    definition_delete.add_argument("definition_name", metavar="WORKLOAD-NAME")
    definition_delete.add_argument(
        "--yes", action="store_true", help="Confirm deletion for queued or scripted use"
    )
    definition_start = _alias_parser(
        workload_actions, "start", help="Accept a Workload Run"
    )
    definition_start.set_defaults(command="start")
    definition_start.add_argument(
        "definition_name", metavar="WORKLOAD-NAME", help="Workload to run"
    )
    definition_start.add_argument(
        "--idempotency-key", metavar="KEY", help="Retry key; generated when omitted"
    )

    run = _alias_parser(commands, "run", aliases=["r"], help="Manage Workload Runs")
    run_actions = run.add_subparsers(dest="run_action", required=True, metavar="ACTION")
    run_list = _alias_parser(run_actions, "list", help="List active Workload Runs")
    run_list.set_defaults(command="runs")
    run_list.add_argument(
        "--limit",
        type=_bounded_int(1, 10),
        metavar="1..10",
        help="Number of runs to return (default: server-defined)",
    )
    run_list.add_argument(
        "--cursor", metavar="CURSOR", help="Opaque cursor from the previous page"
    )
    run_list.add_argument(
        "--phase",
        action="append",
        choices=_RUN_PHASES,
        metavar="PHASE",
        help="Filter by phase; repeat to include multiple phases",
    )
    run_history = _alias_parser(
        run_actions, "history", help="List retained terminal Workload Runs"
    )
    run_history.set_defaults(command="history")
    run_history.add_argument(
        "--limit",
        type=_bounded_int(1, 10),
        metavar="1..10",
        help="Number of runs to return (default: server-defined)",
    )
    run_history.add_argument(
        "--cursor", metavar="CURSOR", help="Opaque cursor from the previous page"
    )
    run_history.add_argument(
        "--phase",
        action="append",
        choices=_RUN_PHASES,
        metavar="PHASE",
        help="Filter by phase; repeat to include multiple phases",
    )
    run_create = _alias_parser(
        run_actions, "create", help="Accept an ad hoc Workload Run"
    )
    run_create.set_defaults(command="run")
    _add_yaml_argument(
        run_create,
        "workload",
        metavar="WORKLOAD-YAML",
        help="YAML file containing a top-level spec",
    )
    run_create.add_argument(
        "--idempotency-key", metavar="KEY", help="Retry key; generated when omitted"
    )
    run_get = _alias_parser(run_actions, "get", help="Inspect a Workload Run")
    run_get.set_defaults(command="inspect")
    run_id = run_get.add_argument("run_id", metavar="RUN-ID", help="Run to inspect")
    run_id.completer = _cached_id_completer("run")
    run_logs = _alias_parser(
        run_actions, "logs", help="Read retained Workload Run logs"
    )
    run_logs.set_defaults(command="logs")
    run_id = run_logs.add_argument(
        "run_id", metavar="RUN-ID", help="Run whose logs to read"
    )
    run_id.completer = _cached_id_completer("run")
    run_logs.add_argument(
        "--component-name", metavar="NAME", help="Show logs for one declared component"
    )
    run_logs.add_argument(
        "--limit",
        type=_bounded_int(1, 1000),
        metavar="1..1000",
        help="Number of log entries to return (default: server-defined)",
    )
    pagination = run_logs.add_mutually_exclusive_group() if foreground else run_logs
    pagination.add_argument(
        "--cursor", metavar="CURSOR", help="Opaque cursor from the previous page"
    )
    if foreground:
        pagination.add_argument(
            "--follow",
            action="store_true",
            help="Follow new log lines until the Run finishes",
        )
    run_exec = _alias_parser(
        run_actions,
        "exec",
        help="Open an interactive terminal in a Workload Run component",
    )
    run_exec.set_defaults(command="exec")
    run_id = run_exec.add_argument(
        "run_id", metavar="RUN-ID", help="Run to open a terminal in"
    )
    run_id.completer = _cached_id_completer("run")
    run_exec.add_argument(
        "--component",
        metavar="NAME",
        help="Component to open a terminal in; required when the Run has several",
    )
    run_exec.add_argument(
        "exec_command",
        nargs="*",
        metavar="COMMAND",
        help="Command to run after --, for example: -- /bin/bash (default: /bin/sh)",
    )
    run_cancel = _alias_parser(
        run_actions, "cancel", help="Request Workload Run cancellation"
    )
    run_cancel.set_defaults(command="cancel")
    run_id = run_cancel.add_argument("run_id", metavar="RUN-ID", help="Run to cancel")
    run_id.completer = _cached_id_completer("run")
    run_wait = _alias_parser(
        run_actions, "wait", help="Wait for a Workload Run to finish"
    )
    run_wait.set_defaults(command="wait", resource="run")
    run_id = run_wait.add_argument(
        "resource_id", metavar="RUN-ID", help="Run ID to observe"
    )
    run_id.completer = _cached_id_completer("run")
    run_wait.add_argument(
        "--timeout",
        type=_positive_float,
        default=300.0,
        metavar="SECONDS",
        help="Maximum time to wait (default: 300)",
    )
    run_wait.add_argument(
        "--interval",
        type=_positive_float,
        default=5.0,
        metavar="SECONDS",
        help="Delay between checks (default: 5)",
    )

    build = _alias_parser(commands, "build", aliases=["b"], help="Manage Image Builds")
    build_actions = build.add_subparsers(
        dest="build_action", required=True, metavar="ACTION"
    )
    build_create = _alias_parser(
        build_actions, "create", help="Accept a one-shot Image Build"
    )
    build_create.set_defaults(command="build")
    _add_yaml_argument(
        build_create,
        "request",
        metavar="IMAGE-BUILD-YAML",
        help="YAML file containing the build request",
    )
    build_create.add_argument(
        "--idempotency-key", metavar="KEY", help="Retry key; generated when omitted"
    )
    build_list = _alias_parser(build_actions, "list", help="List active Image Builds")
    build_list.set_defaults(command="builds")
    build_list.add_argument(
        "--limit",
        type=_bounded_int(1, 10),
        metavar="1..10",
        help="Number of builds to return (default: server-defined)",
    )
    build_list.add_argument(
        "--cursor", metavar="CURSOR", help="Opaque cursor from the previous page"
    )
    build_list.add_argument(
        "--phase",
        action="append",
        choices=_BUILD_PHASES,
        metavar="PHASE",
        help="Filter by phase; repeat to include multiple phases",
    )
    build_history = _alias_parser(
        build_actions, "history", help="List retained terminal Image Builds"
    )
    build_history.set_defaults(command="build-history")
    build_history.add_argument(
        "--limit",
        type=_bounded_int(1, 10),
        metavar="1..10",
        help="Number of builds to return (default: server-defined)",
    )
    build_history.add_argument(
        "--cursor", metavar="CURSOR", help="Opaque cursor from the previous page"
    )
    build_history.add_argument(
        "--phase",
        action="append",
        choices=_BUILD_PHASES,
        metavar="PHASE",
        help="Filter by phase; repeat to include multiple phases",
    )
    build_get = _alias_parser(build_actions, "get", help="Inspect an Image Build")
    build_get.set_defaults(command="inspect-build")
    build_id = build_get.add_argument(
        "build_id", metavar="BUILD-ID", help="Build to inspect"
    )
    build_id.completer = _cached_id_completer("build")
    build_logs = _alias_parser(
        build_actions, "logs", help="Read retained Image Build logs"
    )
    build_logs.set_defaults(command="build-logs")
    build_id = build_logs.add_argument(
        "build_id", metavar="BUILD-ID", help="Build whose logs to read"
    )
    build_id.completer = _cached_id_completer("build")
    build_logs.add_argument(
        "--limit",
        type=_bounded_int(1, 1000),
        metavar="1..1000",
        help="Number of log entries to return (default: server-defined)",
    )
    build_logs.add_argument(
        "--cursor", metavar="CURSOR", help="Opaque cursor from the previous page"
    )
    build_cancel = _alias_parser(
        build_actions, "cancel", help="Request Image Build cancellation"
    )
    build_cancel.set_defaults(command="cancel-build")
    build_id = build_cancel.add_argument(
        "build_id", metavar="BUILD-ID", help="Build to cancel"
    )
    build_id.completer = _cached_id_completer("build")
    build_wait = _alias_parser(
        build_actions, "wait", help="Wait for an Image Build to finish"
    )
    build_wait.set_defaults(command="wait", resource="build")
    build_id = build_wait.add_argument(
        "resource_id", metavar="BUILD-ID", help="Build ID to observe"
    )
    build_id.completer = _cached_id_completer("build")
    build_wait.add_argument(
        "--timeout",
        type=_positive_float,
        default=300.0,
        metavar="SECONDS",
        help="Maximum time to wait (default: 300)",
    )
    build_wait.add_argument(
        "--interval",
        type=_positive_float,
        default=5.0,
        metavar="SECONDS",
        help="Delay between checks (default: 5)",
    )

    image = _alias_parser(
        commands, "image", aliases=["i"], help="Discover tagged Tenant registry images"
    )
    image_actions = image.add_subparsers(
        dest="image_action", required=True, metavar="ACTION"
    )
    image_list = _alias_parser(
        image_actions, "list", help="List tagged images in the Tenant registry"
    )
    image_list.set_defaults(command="images")
    image_list.add_argument(
        "--repository",
        metavar="REPOSITORY",
        help="Filter by Tenant-relative repository",
    )
    image_list.add_argument(
        "--limit",
        type=_bounded_int(1, 100),
        metavar="1..100",
        help="Number of images to return (default: 25)",
    )
    image_import = _alias_parser(
        image_actions, "import", help="Publish an uplinked archive or get import status"
    )
    image_import.set_defaults(command="image-import")
    image_import.epilog = (
        "Actions: list, history, get IMPORT-ID, wait IMPORT-ID, logs IMPORT-ID, cancel IMPORT-ID. "
        "Submit with VOLUME ARCHIVE REPOSITORY:TAG."
    )
    import_volume = image_import.add_argument(
        "volume_or_action", metavar="VOLUME|ACTION"
    )
    import_volume.completer = _import_shell_completer()
    import_archive = image_import.add_argument(
        "archive_or_id", nargs="?", metavar="ARCHIVE|IMPORT-ID"
    )
    import_archive.completer = _import_shell_completer(archive=True)
    import_destination = image_import.add_argument(
        "destination", nargs="?", metavar="REPOSITORY:TAG"
    )
    import_destination.completer = SuppressCompleter()
    image_import.add_argument("--limit", type=_bounded_int(1, 1000))
    image_import.add_argument("--cursor")
    image_import.add_argument("--phase", action="append", choices=_BUILD_PHASES)
    image_import.add_argument("--timeout", type=_positive_float)
    image_import.add_argument("--interval", type=_positive_float)
    image_import.add_argument(
        "--idempotency-key", help="Retry key; generated when omitted"
    )
    leaf_parsers.append(image_import)
    billing = _alias_parser(
        commands, "billing", aliases=["bl"], help="Read Billing Manager information"
    )
    billing.set_defaults(command="billing")
    billing_actions = billing.add_subparsers(
        dest="billing_resource", required=True, metavar="RESOURCE"
    )
    control = _alias_parser(
        billing_actions, "control", help="Read estimated Usage Control Status"
    )
    control_actions = control.add_subparsers(
        dest="billing_action", required=True, metavar="ACTION"
    )
    control_get = _alias_parser(
        control_actions, "get", help="Read estimated Usage Control Status"
    )
    plan = _alias_parser(billing_actions, "plan", help="Read the enrolled Billing Plan")
    plan.set_defaults(billing_action=None)
    usage = _alias_parser(billing_actions, "usage", help="Read current estimated usage")
    usage.set_defaults(billing_action=None)
    usage.add_argument(
        "--compute", action="store_true", help="Show compute reservations"
    )
    usage.add_argument(
        "--storage", action="store_true", help="Show storage reservations"
    )
    usage.add_argument(
        "--enrollment",
        action="store_true",
        help="Show the current Tenant enrollment before usage",
    )
    usage.add_argument(
        "--phase",
        action="append",
        choices=_BILLING_RESERVATION_PHASES,
        metavar="PHASE",
        help="Filter displayed reservations by phase; repeat to include several",
    )
    billing_leaves = [control_get, plan, usage]
    statements = _alias_parser(
        billing_actions, "statement", help="Read Usage Statements"
    )
    statement_actions = statements.add_subparsers(
        dest="billing_action", required=True, metavar="ACTION"
    )
    statement_list = _alias_parser(
        statement_actions, "list", help="List Usage Statements"
    )
    statement_list.add_argument(
        "--limit", type=_bounded_int(1, 100), metavar="1..100", help="Page size"
    )
    statement_list.add_argument("--cursor", metavar="CURSOR", help="Next page cursor")
    statement_get = _alias_parser(
        statement_actions, "get", help="Read a Usage Statement"
    )
    statement_get.add_argument("statement_id", metavar="STATEMENT-ID")
    statement_current = _alias_parser(
        statement_actions, "current", help="Read the current estimated Usage Statement"
    )
    statement_history = _alias_parser(
        statement_actions,
        "history",
        help="Page through supporting Rating Revision history",
    )
    statement_history.add_argument(
        "--statement-id", metavar="STATEMENT-ID", help="Immutable revision to inspect"
    )
    statement_history.add_argument(
        "--limit",
        type=_bounded_int(1, 100),
        metavar="1..100",
        help="Page size (default: 25)",
    )
    statement_history.add_argument(
        "--cursor", metavar="CURSOR", help="Next page cursor"
    )
    billing_leaves.extend(
        (statement_list, statement_get, statement_current, statement_history)
    )
    for billing_leaf in billing_leaves:
        billing_leaf.add_argument(
            "-v",
            "--verbose",
            action="store_true",
            help="Show billing metadata and details; usage also shows all reservations",
        )
    leaf_parsers.extend(
        [
            *workload_actions.choices.values(),
            *run_actions.choices.values(),
            *build_actions.choices.values(),
            *image_actions.choices.values(),
            *billing_leaves,
        ]
    )
    for command_parser in dict.fromkeys(leaf_parsers):
        command_parser.add_argument(
            "--json",
            action="store_true",
            default=argparse.SUPPRESS,
            help=argparse.SUPPRESS,
        )
    return commands


class WaitTimeoutError(RuntimeError):
    pass


async def _wait_for_terminal(
    client: CustomerControllerClient,
    *,
    resource: str,
    resource_id: str,
    timeout: float,
    interval: float,
    progress: Callable[[str], None] | None,
) -> dict:
    started = time.monotonic()
    previous_phase = None
    if resource == "run":
        label, get_resource = "Run", client.get_run
    elif resource == "build":
        label, get_resource = "Build", client.get_build
    else:
        label, get_resource = "Image Import", client.get_image_import
    while True:
        result = await get_resource(resource_id)
        phase = result.get("phase")
        if not isinstance(phase, str):
            raise ValueError(f"{label} {resource_id} response did not include a phase")
        if phase != previous_phase:
            if progress is not None:
                progress(f"{label} {resource_id}: {phase}")
            previous_phase = phase
        if phase in _TERMINAL_PHASES:
            return result
        remaining = timeout - (time.monotonic() - started)
        if remaining <= 0:
            raise WaitTimeoutError(
                f"Timed out waiting for {label} {resource_id} after {timeout:g} seconds"
            )
        await asyncio.sleep(min(interval, remaining))


def _command_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omnicloud-cli",
        description="Commands available in the authenticated OmniCloud shell.",
        epilog="Interactive shell commands: help [COMMAND], clear, quit, exit.",
    )
    _add_command_parsers(parser, required=True, foreground=False)
    return parser


@asynccontextmanager
async def _session(
    username: str,
    tenant: str,
    *,
    tls_context: ssl.SSLContext | None = None,
    gsm_url: str | None = None,
    mode: str = "real",
    connection_timeout: float | None = None,
    request_timeout: float = 120.0,
    command_transport: GSMTransport | None = None,
    password: str | None = None,
    shared_clients=None,
):
    controller_url = (
        os.environ.get("CUSTOMER_CONTROLLER_URL", _DEFAULT_CONTROLLER_URL).rstrip("/")
        + "/"
    )
    billing_manager_url = (
        os.environ.get("BILLING_MANAGER_URL", _DEFAULT_BILLING_MANAGER_URL).rstrip("/")
        + "/"
    )
    headers = {"Accept": "application/json"}
    if gsm_url:
        controller_url = gsm_url + "/customer-controller/"
        billing_manager_url = gsm_url + "/billing-manager/"
        headers["X-GSM-Mode"] = mode
    timeout = httpx.Timeout(request_timeout if gsm_url else 15.0)
    transport = command_transport or (
        GSMTransport(
            gsm_url,
            mode,
            connection_timeout,
            tls_context or _tls_context(False),
            request_timeout,
        )
        if gsm_url
        else None
    )
    if command_transport is not None:
        transport = BorrowedTransport(command_transport)
    tls_context = tls_context or _tls_context(False)
    async with httpx.AsyncClient(
        base_url=controller_url,
        verify=tls_context,
        headers=headers,
        timeout=timeout,
        transport=transport,
    ) as controller_http:
        async with (
            httpx.AsyncClient(
                base_url=billing_manager_url,
                verify=tls_context,
                headers=headers,
                timeout=timeout,
                transport=transport,
            ) as billing_http,
            httpx.AsyncClient(
                verify=tls_context,
                headers=headers,
                timeout=timeout,
                trust_env=not bool(gsm_url),
                follow_redirects=False,
            ) as keycloak_http,
            (
                httpx.AsyncClient(
                    verify=tls_context,
                    timeout=15,
                    trust_env=False,
                    follow_redirects=False,
                )
                if gsm_url
                else nullcontext(None)
            ) as transfer_http,
        ):
            authenticator = (
                shared_clients[0]._ground_auth
                if shared_clients
                else PublicLogin(keycloak_http)
            )
            client_id = _setting("CLIENT_ID", "customer-cli")
            tokens = (
                authenticator.tokens
                if shared_clients
                else await authenticator.authenticate()
            )

            refresh_lock = asyncio.Lock()
            peers = []
            refresh_task = None

            async def refresh_identity(rejected):
                nonlocal refresh_task
                async with refresh_lock:
                    if authenticator.tokens.access_token != rejected:
                        return authenticator.tokens.access_token
                    if refresh_task is None or refresh_task.done():

                        async def renew():
                            refreshed = await authenticator.refresh(client_id=client_id)
                            for peer in peers:
                                peer._access_token = refreshed.access_token
                            return refreshed.access_token

                        refresh_task = asyncio.create_task(renew())
                    task = refresh_task
                return await asyncio.shield(task)

            if shared_clients:
                refresh_identity = shared_clients[0]._refresh_identity
                peers = shared_clients[0]._identity_peers
            authenticator._coordinated_refresh = refresh_identity
            if command_transport is not None:
                command_transport.access_token = lambda: (
                    authenticator.tokens.access_token
                )
                command_transport.refresh_status_token = refresh_identity

            async def refresh_access_token() -> str:
                return await refresh_identity(controller.access_token)

            refresh_access_token.for_token = refresh_identity

            if command_transport is not None:

                async def capture_auth_mode(request):
                    request.headers["X-GSM-Mode"] = command_transport.mode

                keycloak_http.event_hooks["request"].append(capture_auth_mode)

            controller = CustomerControllerClient(
                controller_http,
                access_token=tokens.access_token,
                refresh_access_token=refresh_access_token,
                downlink_base_url=(
                    gsm_url + "/downlink"
                    if gsm_url
                    else os.environ.get("DOWNLINK_SERVICE_URL", _DEFAULT_DOWNLINK_URL)
                ),
            )
            controller._ground_auth = authenticator
            controller._refresh_identity = refresh_identity
            controller._identity_peers = peers
            if gsm_url:
                from omnicloud_cli.transfer_gate import TransferGate

                async def apply_ground_identity(request):
                    if request.url.copy_with(path="/", query=None) != httpx.URL(
                        gsm_url + "/"
                    ):
                        raise ValueError(
                            "Ground request destination does not match the configured origin"
                        )
                    request.headers["Authorization"] = (
                        "Bearer " + authenticator.tokens.access_token
                    )
                    request.headers["Accept"] = "application/json"
                    request.headers.update(VERSION_HEADER)

                transfer_http.event_hooks["request"].append(apply_ground_identity)

                controller._transfer_gate = TransferGate(
                    transfer_http, gsm_url, controller
                )
                controller._transfer_gate.enabled = lambda: (
                    (command_transport.mode if command_transport is not None else mode)
                    == "real"
                )
                if command_transport is not None:

                    def transfer_started():
                        if command_transport.command_canceled:
                            raise asyncio.CancelledError
                        command_transport.service_started = True
                        command_transport.dispatched += 1
                        command_transport.invalidate()

                    controller._transfer_gate.before_send = transfer_started
            billing = BillingManagerClient(
                billing_http,
                access_token=tokens.access_token,
                refresh_access_token=refresh_access_token,
            )
            peers.extend((controller, billing))
            try:
                yield controller, billing
            finally:
                peers.remove(controller)
                peers.remove(billing)
                if shared_clients is None and refresh_task is not None:
                    refresh_task.cancel()
                    await asyncio.gather(refresh_task, return_exceptions=True)


def _check_controller_dns(controller_url: str) -> None:
    parsed = urlparse(controller_url)
    if parsed.hostname is None:
        return
    try:
        socket.getaddrinfo(parsed.hostname, parsed.port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        if parsed.hostname == "api.dphi.space":
            raise RuntimeError(
                "Cannot resolve api.dphi.space. Check your public DNS and network connection, "
                "or set CUSTOMER_CONTROLLER_URL only when intentionally targeting another endpoint."
            ) from exc
        raise RuntimeError(f"Cannot resolve OmniCloud host {parsed.hostname}.") from exc


def _check_billing_dns(billing_manager_url: str) -> None:
    parsed = urlparse(billing_manager_url)
    if parsed.hostname is None:
        return
    try:
        socket.getaddrinfo(parsed.hostname, parsed.port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise RuntimeError(
            f"Cannot resolve Billing Manager host {parsed.hostname}. "
            "Check your network connection or BILLING_MANAGER_URL."
        ) from exc


def _check_keycloak_dns(token_url: str) -> None:
    parsed = urlparse(token_url)
    if parsed.hostname is None:
        return
    try:
        socket.getaddrinfo(parsed.hostname, parsed.port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        if parsed.hostname == "keycloak.dphi.space":
            raise RuntimeError(
                "Cannot resolve keycloak.dphi.space. Check your public DNS and network connection, "
                "or set KEYCLOAK_URL or KEYCLOAK_TOKEN_URL only when intentionally targeting another endpoint."
            ) from exc
        raise RuntimeError(f"Cannot resolve Keycloak host {parsed.hostname}.") from exc


def _is_wait_command(args: argparse.Namespace) -> bool:
    return args.command == "wait" or (
        args.command == "image-import"
        and args.volume_or_action == "wait"
        and args.destination is None
        and ":" not in (args.archive_or_id or "")
    )


async def _execute_image_import(
    client: CustomerControllerClient,
    args: argparse.Namespace,
    progress: Callable[[str], None] | None,
) -> dict:
    action = args.volume_or_action
    target = args.archive_or_id
    options = {
        name
        for name in (
            "idempotency_key",
            "limit",
            "cursor",
            "phase",
            "timeout",
            "interval",
        )
        if getattr(args, name, None) is not None
    }
    if args.destination is not None:
        if options - {"idempotency_key"}:
            raise ValueError("image import submission takes only --idempotency-key")
        repository, separator, tag = args.destination.rpartition(":")
        if not separator or not repository or not tag:
            raise ValueError("the image destination must be REPOSITORY:TAG")
        if args.idempotency_key is None:
            args.idempotency_key = uuid4().hex
        key = args.idempotency_key
        return {
            "idempotencyKey": key,
            "import": await client.create_image_import(
                request={
                    "archivePath": target,
                    "volume": action,
                    "image": {"repository": repository, "tag": tag},
                },
                idempotency_key=key,
            ),
        }
    allowed = {
        "list": {"limit", "cursor", "phase"},
        "history": {"limit", "cursor", "phase"},
        "get": set(),
        "cancel": set(),
        "logs": {"limit", "cursor"},
        "wait": {"timeout", "interval"},
    }
    if action not in allowed or (target is not None and ":" in target):
        raise ValueError("submit with image import VOLUME ARCHIVE REPOSITORY:TAG")
    if options - allowed[action]:
        raise ValueError(f"unsupported options for image import {action}")
    if action in {"list", "history"}:
        if target or (args.limit is not None and args.limit > 10):
            raise ValueError(
                f"image import {action} takes no ID and a limit from 1 to 10"
            )
        phases = args.phase
        if action == "history" and not phases:
            phases = sorted(_TERMINAL_PHASES)
        return await client.list_image_imports(
            limit=args.limit, cursor=args.cursor, phases=phases
        )
    if not target:
        raise ValueError(f"image import {action} requires an Import ID")
    if action == "get":
        return await client.get_image_import(target)
    if action == "cancel":
        return await client.cancel_image_import(target)
    if action == "logs":
        return await client.get_image_import_logs(
            target, limit=args.limit, cursor=args.cursor
        )
    return await _wait_for_terminal(
        client,
        resource="import",
        resource_id=target,
        timeout=args.timeout or 300.0,
        interval=args.interval or 5.0,
        progress=progress,
    )


async def _execute(
    client: CustomerControllerClient,
    args: argparse.Namespace,
    *,
    billing_client: BillingManagerClient | None = None,
    progress: Callable[[str], None] | None = None,
    transfer_progress: TransferCallback | None = None,
) -> object:
    if args.command == "billing":
        if billing_client is None:
            raise RuntimeError("Billing Manager client is unavailable")
        if args.billing_resource == "control":
            return await billing_client.get_control()
        if args.billing_resource == "plan":
            return await billing_client.get_plan()
        if args.billing_resource == "usage":
            usage = await billing_client.get_current_usage()
            if not args.enrollment:
                return usage
            return {"usage": usage, "enrollment": await billing_client.get_plan()}
        if args.billing_action == "current":
            return await billing_client.get_current_statement()
        if args.billing_action == "list":
            return await billing_client.list_statements(
                limit=args.limit, cursor=args.cursor
            )
        if args.billing_action == "history":
            return await billing_client.list_rating_revisions(
                statement_id=args.statement_id, limit=args.limit, cursor=args.cursor
            )
        return await billing_client.get_statement(args.statement_id)
    if args.command == "list":
        return await client.list_definitions()
    if args.command == "storage":
        if args.storage_command == "create":
            return await client.create_storage_volume(args.name, args.size)
        if args.storage_command == "get":
            return await client.get_storage_volume(args.name)
        if args.storage_command == "list":
            return await client.list_storage_volumes(
                limit=args.limit, cursor=args.cursor
            )
        if args.storage_command == "summary":
            return await client.get_storage_summary()
        if args.storage_command == "delete":
            return await client.delete_storage_volume(args.name)
        if args.storage_command == "files":
            return await client.list_files(
                args.pvc_name,
                path=args.path,
                depth=args.depth,
                breadth_first=args.breadth_first,
            )
        if args.storage_command == "uplink":
            return await client.uplink_file(
                args.pvc_name,
                args.local_path,
                args.remote_path,
                **(
                    {"transfer_progress": transfer_progress}
                    if transfer_progress
                    else {}
                ),
                **(
                    {"snapshot": args.input_bytes}
                    if hasattr(args, "input_bytes")
                    else {}
                ),
            )
        if args.storage_command == "downlink":
            return await client.downlink_file(
                args.pvc_name,
                args.remote_path,
                args.local_path,
                **(
                    {"transfer_progress": transfer_progress}
                    if transfer_progress
                    else {}
                ),
            )
        raise ValueError(f"unsupported storage action: {args.storage_command}")
    if args.command == "get":
        return await client.get_definition(args.definition_name)
    if args.command == "delete-definition":
        return await client.delete_definition(args.definition_name)
    if args.command == "runs":
        return await client.list_active_runs(
            limit=args.limit,
            cursor=args.cursor,
            phases=args.phase,
        )
    if args.command == "history":
        return await client.list_active_runs(
            limit=args.limit,
            cursor=args.cursor,
            phases=args.phase or ["Succeeded", "Failed", "Canceled"],
        )
    if args.command == "create":
        key = args.idempotency_key or uuid4().hex
        return {
            "idempotencyKey": key,
            **(
                await client.create_definition(
                    args.definition_name,
                    spec=(
                        args.input_spec
                        if hasattr(args, "input_spec")
                        else _workload_spec(args.workload)
                    ),
                    idempotency_key=key,
                )
            ),
        }
    if args.command == "update":
        return await client.update_definition(
            args.definition_name,
            spec=(
                args.input_spec
                if hasattr(args, "input_spec")
                else _workload_spec(args.workload)
            ),
        )
    if args.command == "run":
        key = args.idempotency_key or uuid4().hex
        return {
            "idempotencyKey": key,
            "run": await client.start_ad_hoc_run(
                spec=(
                    args.input_spec
                    if hasattr(args, "input_spec")
                    else _workload_spec(args.workload)
                ),
                idempotency_key=key,
            ),
        }
    if args.command == "build":
        key = args.idempotency_key or uuid4().hex
        return {
            "idempotencyKey": key,
            "build": await client.create_build(
                request=(
                    args.input_request
                    if hasattr(args, "input_request")
                    else _build_request(args.request)
                ),
                idempotency_key=key,
            ),
        }
    if args.command == "builds":
        return await client.list_builds(
            limit=args.limit, cursor=args.cursor, phases=args.phase
        )
    if args.command == "image-import":
        return await _execute_image_import(client, args, progress)
    if args.command == "images":
        return await client.list_images(repository=args.repository, limit=args.limit)
    if args.command == "build-history":
        return await client.list_builds(
            limit=args.limit,
            cursor=args.cursor,
            phases=args.phase or ["Succeeded", "Failed", "Canceled"],
        )
    if args.command == "inspect-build":
        return await client.get_build(args.build_id)
    if args.command == "build-logs":
        return await client.get_build_logs(
            args.build_id, limit=args.limit, cursor=args.cursor
        )
    if args.command == "cancel-build":
        return await client.cancel_build(args.build_id)
    if args.command == "start":
        key = args.idempotency_key or uuid4().hex
        return {
            "idempotencyKey": key,
            "run": await client.start_run(args.definition_name, idempotency_key=key),
        }
    if args.command == "inspect":
        return await client.get_run(args.run_id)
    if args.command == "logs":
        return await client.get_logs(
            args.run_id,
            component_name=args.component_name,
            limit=args.limit,
            cursor=args.cursor,
        )
    if args.command == "wait":
        return await _wait_for_terminal(
            client,
            resource=args.resource,
            resource_id=args.resource_id,
            timeout=args.timeout,
            interval=args.interval,
            progress=progress,
        )
    return await client.cancel_run(args.run_id)


def _workload_spec(path: Path) -> dict:
    try:
        document = yaml.safe_load(path.read_text())
    except OSError as error:
        raise ValueError(f"Could not read workload file {path}: {error}") from error
    except yaml.YAMLError as error:
        raise ValueError(f"Could not parse workload file {path}: {error}") from error
    if not isinstance(document, dict) or not isinstance(document.get("spec"), dict):
        raise ValueError(f"Workload file {path} must contain a top-level spec object")
    return document["spec"]


def _build_request(path: Path) -> dict:
    try:
        document = yaml.safe_load(path.read_text())
    except OSError as error:
        raise ValueError(f"Could not read image build file {path}: {error}") from error
    except yaml.YAMLError as error:
        raise ValueError(f"Could not parse image build file {path}: {error}") from error
    if not isinstance(document, dict):
        raise ValueError(f"Image build file {path} must contain a top-level object")
    return document


def _completion_candidates(
    line: str,
    text: str,
    known_run_ids: set[str],
    known_build_ids: set[str] | None = None,
) -> list[str]:
    if not line.strip() or (len(line.split()) == 1 and not line.endswith(" ")):
        candidates = [command for command in _COMMANDS if command.startswith(text)]
        return candidates
    if commands := _command_completions(line, text):
        return commands
    words = _canonical_words(line.split())
    if words[0] == "billing" and len(words) >= 2:
        if words[1] == "usage":
            if words[-1] == "--phase" and line.endswith(" "):
                return list(_BILLING_RESERVATION_PHASES)
            if len(words) >= 4 and words[-2] == "--phase":
                return [
                    phase
                    for phase in _BILLING_RESERVATION_PHASES
                    if phase.startswith(text)
                ]
            options = (
                "--verbose",
                "--compute",
                "--storage",
                "--enrollment",
                "--phase",
            )
            return [option for option in options if option.startswith(text)]
    if (
        words[0] == "run"
        and len(words) >= 2
        and words[1] in {"get", "logs", "exec", "cancel", "wait"}
    ):
        return [run_id for run_id in sorted(known_run_ids) if run_id.startswith(text)]
    if (
        words[0] == "build"
        and len(words) >= 2
        and words[1] in {"get", "logs", "cancel", "wait"}
    ):
        return [
            build_id
            for build_id in sorted(known_build_ids or set())
            if build_id.startswith(text)
        ]
    return []


def _remember_run_ids(
    result: object, known_run_ids: set[str], *, tenant: str | None = None
) -> None:
    if not isinstance(result, dict):
        return
    observed_ids: set[str] = set()
    run = result.get("run")
    if isinstance(run, dict) and isinstance(run.get("runId"), str):
        known_run_ids.add(run["runId"])
        observed_ids.add(run["runId"])
    if isinstance(result.get("runId"), str):
        known_run_ids.add(result["runId"])
        observed_ids.add(result["runId"])
    runs = result.get("runs")
    if isinstance(runs, list):
        observed_ids.update(
            run["runId"]
            for run in runs
            if isinstance(run, dict) and isinstance(run.get("runId"), str)
        )
        known_run_ids.update(observed_ids)
    _cache_ids(tenant, "run", observed_ids)


def _remember_build_ids(
    result: object, known_build_ids: set[str], *, tenant: str | None = None
) -> None:
    if not isinstance(result, dict):
        return
    observed_ids: set[str] = set()
    build = result.get("build")
    if isinstance(build, dict) and isinstance(build.get("buildId"), str):
        known_build_ids.add(build["buildId"])
        observed_ids.add(build["buildId"])
    if isinstance(result.get("buildId"), str):
        known_build_ids.add(result["buildId"])
        observed_ids.add(result["buildId"])
    builds = result.get("builds")
    if isinstance(builds, list):
        observed_ids.update(
            build["buildId"]
            for build in builds
            if isinstance(build, dict) and isinstance(build.get("buildId"), str)
        )
        known_build_ids.update(observed_ids)
    _cache_ids(tenant, "build", observed_ids)


def _billing_label(value: str) -> str:
    words: list[str] = []
    start = 0
    for index, character in enumerate(value):
        if index > start and character.isupper():
            words.append(value[start:index])
            start = index
    words.append(value[start:])
    return " ".join(word.capitalize() for word in words)


def _billing_value(value: object, *, field: str | None = None) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if field == "reservationId":
        return str(value)[:12]
    if field and field.endswith(("At", "Until")) and isinstance(value, str):
        try:
            return (
                datetime.fromisoformat(value)
                .isoformat(sep=" ", timespec="minutes")
                .replace("+00:00", "Z")
            )
        except ValueError:
            return value
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if field in _BILLING_DECIMAL_FIELDS:
        try:
            return f"{Decimal(str(value)):.2f}"
        except (InvalidOperation, ValueError):
            pass
    return str(value)


def _billing_mapping_table(title: str, values: dict[str, object]) -> Table:
    table = Table("Field", "Value", title=title)
    for key, value in values.items():
        table.add_row(_billing_label(key), _billing_value(value, field=key))
    return table


def _billing_records_table(
    title: str,
    records: list[dict[str, object]],
    columns: list[str] | tuple[str, ...],
    *,
    labels: dict[str, str] | None = None,
) -> Table:
    labels = labels or {}
    table = Table(
        *(labels.get(key, _billing_label(key)) for key in columns), title=title
    )
    for record in records:
        table.add_row(
            *(
                "Unlimited"
                if key
                in {
                    "overageLimitQuantity",
                    "remainingOverageQuantity",
                    "initialOverageLimitQuantity",
                }
                and record.get("overageEnabled")
                and key in record
                and record[key] is None
                else _billing_value(record.get(key), field=key)
                for key in columns
            )
        )
    return table


def _billing_concurrent_limit(record: dict[str, object]) -> dict[str, object]:
    units = {"cpu": "cores", "memory": "GiB", "gpu": "GPU accesses", "storage": "GiB"}
    meter = str(record.get("meter"))
    if meter not in units or not {
        "capacityLimit",
        "concurrentAccessLimit",
    }.intersection(record):
        return record
    limit = record.get("concurrentAccessLimit") or record.get("capacityLimit")
    display = {
        key: value
        for key, value in record.items()
        if key not in {"capacityLimit", "concurrentAccessLimit"}
    }
    display["concurrentLimit"] = (
        None if limit is None else f"{Decimal(str(limit)).normalize():f} {units[meter]}"
    )
    return display


def _billing_list_table(title: str, values: list[object]) -> Table:
    records = [
        _billing_concurrent_limit(value) for value in values if isinstance(value, dict)
    ]
    if len(records) == len(values) and records:
        columns = list(dict.fromkeys(key for record in records for key in record))
        return _billing_records_table(title, records, columns)

    table = Table("Value", title=title)
    if not values:
        table.add_row("(empty)")
    else:
        for value in values:
            table.add_row(_billing_value(value))
    return table


def _billing_compute_reservations(values: list[object]) -> Table:
    records: list[dict[str, object]] = []
    for value in values:
        if not isinstance(value, dict):
            continue
        allocations = value.get("allocations")
        flattened = dict(value)
        if isinstance(allocations, dict):
            flattened.update(allocations)
        records.append(flattened)
    return _billing_records_table(
        "Compute Reservations",
        records,
        _BILLING_COMPUTE_RESERVATION_COLUMNS,
        labels=_BILLING_COMPUTE_RESERVATION_LABELS,
    )


def _render_compute_reservations(values: list[object]) -> None:
    console.print(_billing_compute_reservations(values))
    for reservation in values:
        if not isinstance(reservation, dict):
            continue
        corrections = reservation.get("corrections")
        if not isinstance(corrections, list):
            continue
        for correction in corrections:
            if isinstance(correction, dict):
                console.print(
                    _billing_mapping_table(
                        "Compute Reservation Correction",
                        {
                            "reservationId": reservation.get("reservationId"),
                            **correction,
                        },
                    )
                )


def _billing_storage_reservations(values: list[object]) -> Table:
    records = [value for value in values if isinstance(value, dict)]
    return _billing_records_table(
        "Storage Reservations", records, _BILLING_STORAGE_RESERVATION_COLUMNS
    )


def _billing_usage_tables(meters: object) -> tuple[Table, Table]:
    values = meters if isinstance(meters, list) else []
    records = [value for value in values if isinstance(value, dict)]
    return (
        _billing_records_table(
            "Monthly Usage",
            records,
            _BILLING_USAGE_COLUMNS,
            labels=_BILLING_USAGE_LABELS,
        ),
        _billing_records_table(
            "Resource Overage",
            records,
            _BILLING_OVERAGE_COLUMNS,
            labels=_BILLING_OVERAGE_LABELS,
        ),
    )


def _filter_billing_reservations(
    values: object, phases: list[str] | None
) -> list[object]:
    records = values if isinstance(values, list) else []
    if not phases:
        return records
    selected = set(phases)
    return [
        record
        for record in records
        if isinstance(record, dict) and record.get("status") in selected
    ]


def _render_billing_usage(result: object, args: argparse.Namespace) -> None:
    usage = result
    if args.storage:
        if args.enrollment and isinstance(result, dict):
            usage = result.get("usage")
        console.print(
            _billing_storage_reservations(
                _filter_billing_reservations(
                    usage.get("storageReservations")
                    if isinstance(usage, dict)
                    else None,
                    args.phase,
                )
            )
        )
        return
    if args.enrollment and isinstance(result, dict):
        enrollment = result.get("enrollment")
        usage = result.get("usage")
        _render_billing_tables(
            enrollment, title="Tenant Enrollment", verbose=args.verbose
        )

    console.print("[bold]Billing Manager · Current Usage[/bold]")
    if not isinstance(usage, dict):
        if args.verbose:
            console.print(_billing_mapping_table("Details", {"value": usage}))
        else:
            console.print(_billing_value(usage))
        return

    if args.verbose:
        scalar_values = {
            key: value
            for key, value in usage.items()
            if not isinstance(value, (dict, list))
        }
        if scalar_values:
            console.print(_billing_mapping_table("Details", scalar_values))
        for key, value in usage.items():
            if key in {
                "meters",
                "computeReservations",
                "storageReservations",
                "storageUsage",
            }:
                continue
            if isinstance(value, dict):
                console.print(_billing_mapping_table(_billing_label(key), value))
            elif isinstance(value, list):
                console.print(_billing_list_table(_billing_label(key), value))

    for table in _billing_usage_tables(usage.get("meters")):
        console.print(table)

    summary = usage.get("storageUsage")
    if isinstance(summary, dict):
        table = Table(
            "Observed (GiB-hours)", title="Provisioned Storage Usage", min_width=32
        )
        table.add_row(
            _billing_value(summary.get("observedQuantity"), field="observedQuantity")
        )
        console.print(table)

    phases = args.phase
    show_compute = args.verbose or args.compute or (bool(phases) and not args.storage)
    show_storage = args.verbose or args.storage
    if show_compute:
        _render_compute_reservations(
            _filter_billing_reservations(usage.get("computeReservations"), phases)
        )
    if show_storage:
        console.print(
            _billing_storage_reservations(
                _filter_billing_reservations(usage.get("storageReservations"), phases)
            )
        )


def _render_billing_tables(
    result: object,
    *,
    title: str,
    split_usage_meters: bool = False,
    verbose: bool = False,
) -> None:
    heading = f"Billing Manager · {title}"
    if not isinstance(result, dict):
        console.print(f"[bold]{heading}[/bold]")
        if verbose:
            console.print(_billing_mapping_table("Details", {"value": result}))
        else:
            console.print(_billing_value(result))
        return

    console.print(f"[bold]{heading}[/bold]")
    scalar_values = {
        key: value
        for key, value in result.items()
        if not isinstance(value, (dict, list))
    }
    sections = {
        key: value for key, value in result.items() if isinstance(value, (dict, list))
    }
    if verbose and scalar_values:
        console.print(_billing_mapping_table("Details", scalar_values))
    elif result.get("nextCursor"):
        console.print(f"Next Cursor: {result['nextCursor']}")
    for key, value in sections.items():
        section_title = _billing_label(key)
        if isinstance(value, dict):
            console.print(_billing_mapping_table(section_title, value))
        elif split_usage_meters and key == "meters" and isinstance(value, list):
            for table in _billing_usage_tables(value):
                console.print(table)
        elif key == "computeReservations" and isinstance(value, list):
            _render_compute_reservations(value)
        elif key == "storageReservations" and isinstance(value, list):
            console.print(_billing_storage_reservations(value))
        else:
            console.print(_billing_list_table(section_title, value))


def _billing_plan_display(result: object, *, verbose: bool) -> object:
    if not isinstance(result, dict) or not isinstance(
        result.get("effectiveCapacity"), dict
    ):
        return result
    display = {
        key: value for key, value in result.items() if key != "effectiveCapacity"
    }
    terms = result.get("meterTerms")
    if not isinstance(terms, list):
        return result
    effective = result["effectiveCapacity"]
    current_terms = []
    for term in terms:
        if not isinstance(term, dict):
            current_terms.append(term)
            continue
        current = dict(term)
        meter = term.get("meter")
        field = "concurrentAccessLimit" if meter == "gpu" else "capacityLimit"
        if meter in effective and effective[meter] is not None:
            current[field] = effective[meter]
        current_terms.append(current)
    display["meterTerms"] = current_terms
    if verbose:
        display["enrolledMeterTerms"] = terms
    return display


def _render_billing(result: object, args: argparse.Namespace, *, as_json: bool) -> None:
    if as_json:
        console.print_json(json.dumps(result))
        return
    if args.billing_resource == "control" and isinstance(result, dict):
        render_control(console, result)
        if args.verbose:
            _render_billing_tables(result, title="Control Details", verbose=True)
        return
    if args.billing_resource == "plan":
        result = _billing_plan_display(result, verbose=args.verbose)
    if args.billing_resource == "usage":
        _render_billing_usage(result, args)
        return
    title = {
        "control": "Usage Control Status",
        "plan": "Billing Plan",
        "usage": "Current Usage",
        "statement": (
            "Rating Revision History"
            if getattr(args, "billing_action", None) == "history"
            else "Usage Statements"
            if getattr(args, "billing_action", None) == "list"
            else "Current Usage Statement"
            if getattr(args, "billing_action", None) == "current"
            else "Usage Statement"
        ),
    }[args.billing_resource]
    _render_billing_tables(
        result,
        title=title,
        verbose=args.verbose,
        split_usage_meters=args.billing_resource == "statement"
        and args.billing_action not in {"list", "history"},
    )


def _render_storage(result: dict, action: str) -> None:
    if action == "delete":
        console.print(
            f"Deletion accepted for Storage Volume {result['name']}: {result['phase']}. Cleanup is asynchronous.",
            markup=False,
        )
        return
    if action == "summary":
        table = Table("Allocation", "Quantity", "Bytes", title="Tenant Storage Summary")
        for label, key in (
            ("Active requested", "activeRequested"),
            ("Quota used", "quotaUsed"),
        ):
            table.add_row(label, result[key]["quantity"], str(result[key]["bytes"]))
        console.print(table)
        policy = Table("Count / Policy", "Value")
        for label, key in (
            ("Active volumes", "activeVolumeCount"),
            ("Terminating volumes", "terminatingVolumeCount"),
            ("Minimum volume size", "minimumVolumeSize"),
            ("Maximum volume size", "maximumVolumeSize"),
        ):
            policy.add_row(label, str(result[key]))
        for label, key in (
            ("Customer aggregate allowance", "customerMaximumTotalSize"),
            ("Namespace maximum", "namespaceMaximumSize"),
        ):
            value = result.get(key)
            policy.add_row(label, "Unavailable" if value is None else str(value))
        console.print(policy)
        return
    if action == "list":
        if result["items"]:
            table = Table(
                "Volume",
                "Phase",
                "Requested",
                "Ownership",
                "Deleting",
                title="Tenant Storage Volumes",
            )
            for volume in result["items"]:
                table.add_row(
                    volume["name"],
                    volume["phase"],
                    volume["requestedSize"],
                    volume["ownership"],
                    "yes" if volume["deleting"] else "no",
                )
            console.print(table)
        else:
            console.print("No tenant Storage Volumes found.")
        if cursor := result.get("nextCursor"):
            console.print(f"Next cursor: {cursor}", markup=False, soft_wrap=True)
        return
    table = Table("Field", "Value", title="Storage Volume")
    for label, key in (
        ("Name", "name"),
        ("Phase", "phase"),
        ("Requested size", "requestedSize"),
        ("Capacity", "capacity"),
        ("Storage class", "storageClass"),
        ("Ownership", "ownership"),
        ("Deleting", "deleting"),
        ("Created at", "createdAt"),
        ("Directory", "directoryName"),
        ("Access phase", "accessPhase"),
    ):
        value = result.get(key)
        table.add_row(label, "-" if value is None else str(value))
    console.print(table)


def _render(
    result: object,
    *,
    as_json: bool,
    detail: bool = False,
    history: bool = False,
    file_tree_root: str | None = None,
    storage_action: str | None = None,
) -> None:
    if as_json:
        console.print_json(json.dumps(result))
        return
    if storage_action in {"create", "get", "list", "summary", "delete"}:
        _render_storage(result, storage_action)
        return
    if (
        isinstance(result, dict)
        and isinstance(result.get("idempotencyKey"), str)
        and isinstance(result.get("run"), dict)
    ):
        result = {**result["run"], "idempotencyKey": result["idempotencyKey"]}
    elif (
        isinstance(result, dict)
        and isinstance(result.get("idempotencyKey"), str)
        and isinstance(result.get("build"), dict)
    ):
        result = {**result["build"], "idempotencyKey": result["idempotencyKey"]}
    if (
        isinstance(result, dict)
        and isinstance(result.get("buildId"), str)
        and isinstance(result.get("phase"), str)
        and isinstance(result.get("image"), str)
    ):
        lines = [
            f"Build {result['buildId']}: {result['phase']}",
            f"Image: {result['image']}",
            f"Accepted: {result.get('acceptedAt', '')}",
        ]
        if isinstance(result.get("digest"), str):
            lines.append(f"Digest: {result['digest']}")
        if isinstance(result.get("idempotencyKey"), str):
            lines.append(f"Idempotency key: {result['idempotencyKey']}")
        console.print(Panel.fit("\n".join(lines), title="OmniCloud"))
        return
    if isinstance(result, list):
        table = Table("Workload", "Revision", "Components")
        for definition in result:
            table.add_row(
                definition["name"],
                str(definition["revision"]),
                str(len(definition["spec"]["components"])),
            )
        console.print(table)
        return
    if isinstance(result, dict) and "files" in result:
        files = result["files"]
        if not files:
            console.print("No files found in tenant storage.")
            return
        _render_file_tree(files, root_label=file_tree_root or ".")
        return
    if (
        isinstance(result, dict)
        and isinstance(result.get("name"), str)
        and isinstance(result.get("revision"), int)
        and isinstance(result.get("spec"), dict)
        and isinstance(result["spec"].get("components"), list)
    ):
        table = Table("Workload", "Revision", "Components")
        table.add_row(
            result["name"],
            str(result["revision"]),
            str(len(result["spec"]["components"])),
        )
        console.print(table)
        mounts = Table(
            "Component", "Volume", "Path", title="Workload Mounts (read-write)"
        )
        for component in result["spec"]["components"]:
            if component.get("mounts") is None:
                mounts.add_row(component["name"], "default (implicit)", "/data")
            if component.get("mounts") == []:
                mounts.add_row(component["name"], "none", "—")
            explicit_mounts = component.get("mounts") or []
            for mount in explicit_mounts:
                mounts.add_row(component["name"], mount["volume"], mount["path"])
        console.print(mounts)
        return
    if (
        isinstance(result, dict)
        and isinstance(result.get("runId"), str)
        and isinstance(result.get("phase"), str)
        and isinstance(result.get("components"), list)
    ):
        if detail:
            _render_run_detail(result)
            return
        lines = [f"Run {result['runId']}: {result['phase']}"] + [
            f"{component['name']}: {component['phase']}"
            for component in result["components"]
            if isinstance(component, dict)
            and isinstance(component.get("name"), str)
            and isinstance(component.get("phase"), str)
        ]
        if isinstance(result.get("idempotencyKey"), str):
            lines.append(f"Idempotency key: {result['idempotencyKey']}")
        console.print(Panel.fit("\n".join(lines), title="OmniCloud"))
        return
    if isinstance(result, dict) and "runs" in result:
        runs = result["runs"]
        if not runs:
            console.print(
                "No retained terminal Workload Runs found."
                if history
                else "No active Workload Runs found."
            )
            return
        table = (
            Table("Run ID", "Phase", "Details", title="Run History")
            if history
            else Table("Run ID", "Source", "Accepted At", "Phase", "Components")
        )
        for run in runs:
            definition = run.get("definition")
            source = (
                f"{definition['name']} (revision {definition['revision']})"
                if definition is not None
                else "Ad hoc"
            )
            components = _format_component_summary(run["components"])
            if history:
                table.add_row(
                    run["runId"],
                    run["phase"],
                    "\n".join(
                        [
                            f"Source: {source}",
                            f"Accepted: {run['acceptedAt']}",
                            f"Finished: {run.get('finishedAt', '')}",
                            f"Components: {components}",
                        ]
                    ),
                )
            else:
                table.add_row(
                    run["runId"], source, run["acceptedAt"], run["phase"], components
                )
        console.print(table)
        if next_cursor := result.get("nextCursor"):
            console.print(f"Next cursor: {next_cursor}")
        return
    if isinstance(result, dict) and isinstance(result.get("import"), dict):
        result = {**result["import"], "idempotencyKey": result.get("idempotencyKey")}
    if isinstance(result, dict) and isinstance(result.get("importId"), str):
        lines = [
            f"Image Import {result['importId']}",
            f"Phase: {result['phase']}",
            result["image"],
        ]
        lines.extend(
            f"{label}: {result[key]}"
            for key, label in (
                ("digest", "Digest"),
                ("reason", "Reason"),
                ("idempotencyKey", "Idempotency key"),
            )
            if result.get(key)
        )
        console.print(Panel.fit(Text("\n".join(lines)), title="OmniCloud"))
        return
    if isinstance(result, dict) and "imports" in result:
        table = Table("Import ID", "Phase", "Image", "Accepted At", "Result")
        for item in result["imports"]:
            table.add_row(
                item["importId"],
                item["phase"],
                item["image"],
                item["acceptedAt"],
                item.get("digest") or item.get("reason") or "",
            )
        if result["imports"]:
            console.print(table)
        else:
            console.print("No Image Imports found.")
        if next_cursor := result.get("nextCursor"):
            console.print(f"Next cursor: {next_cursor}")
        return
    if isinstance(result, dict) and "builds" in result:
        builds = result["builds"]
        if not builds:
            console.print(
                "No retained terminal Image Builds found."
                if history
                else "No active Image Builds found."
            )
            return
        table = (
            Table("Build ID", "Phase", "Details", title="Image Build History")
            if history
            else Table("Build ID", "Image", "Accepted At", "Phase")
        )
        for build in builds:
            if history:
                details = [
                    f"Image: {build['image']}",
                    f"Accepted: {build['acceptedAt']}",
                    f"Finished: {build.get('finishedAt', '')}",
                ]
                if digest := build.get("digest"):
                    details.append(f"Digest: {digest}")
                table.add_row(build["buildId"], build["phase"], "\n".join(details))
            else:
                table.add_row(
                    build["buildId"],
                    build["image"],
                    build["acceptedAt"],
                    build["phase"],
                )
        console.print(table)
        if next_cursor := result.get("nextCursor"):
            console.print(f"Next cursor: {next_cursor}")
        return
    if isinstance(result, dict) and "artifacts" in result:
        artifacts = result["artifacts"]
        if not artifacts:
            console.print("No tagged registry images found.")
            return
        table = Table(
            "Repository",
            "Tag",
            "Digest",
            "Size",
            "Pushed At",
            title="Tenant Registry Images",
        )
        for artifact in artifacts:
            table.add_row(
                artifact["repository"],
                artifact["tag"],
                artifact["digest"],
                str(artifact["size"]),
                artifact["pushedAt"],
            )
        console.print(table)
        if result.get("truncated") is True:
            console.print(
                "Results are truncated; refine --repository or increase --limit."
            )
        return
    if isinstance(result, dict) and "logs" in result:
        for entry in result["logs"]:
            component_name = entry["componentName"]
            color = _COMPONENT_COLORS[
                int(sha256(component_name.encode()).hexdigest(), 16)
                % len(_COMPONENT_COLORS)
            ]
            line = Text()
            line.append(entry["timestamp"], style="dim")
            line.append(" ")
            line.append(component_name, style=color)
            line.append(": ")
            line.append(entry["line"].rstrip("\r\n"))
            console.print(line)
        if next_cursor := result.get("nextCursor"):
            console.print(f"Next cursor: {next_cursor}")
        return
    console.print(Panel.fit(json.dumps(result, indent=2), title="OmniCloud"))


def _render_file_tree(files: object, *, root_label: str) -> None:
    root = {"directories": {}, "files": {}}
    root_parts = (
        PurePosixPath(root_label.rstrip("/")).parts if root_label != "." else ()
    )
    for file in files if isinstance(files, list) else []:
        if not isinstance(file, dict):
            continue
        path = file.get("path")
        if not isinstance(path, str) or not path:
            continue
        size = file.get("size")
        parts = PurePosixPath(path).parts
        if root_parts and parts[: len(root_parts)] == root_parts:
            parts = parts[len(root_parts) :]
        if not parts:
            continue
        node = root
        for part in parts[:-1]:
            node = node["directories"].setdefault(
                part, {"directories": {}, "files": {}}
            )
        node["files"][parts[-1]] = size

    tree = Tree(Text(root_label))

    def add_children(parent: Tree, node: dict) -> None:
        for name in sorted(node["directories"]):
            child = parent.add(Text(f"{name}/"))
            add_children(child, node["directories"][name])
        for name in sorted(node["files"]):
            label = Text(name)
            size = node["files"][name]
            if isinstance(size, int) and size >= 0:
                label.append(f" {_format_file_size(size)}", style="dim")
            parent.add(label)

    add_children(tree, root)
    console.print(tree)


def _format_file_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    value = float(size)
    for unit in ("KB", "MB", "GB"):
        value /= 1024
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}"
    raise AssertionError("unreachable")


def _file_tree_root(args: argparse.Namespace) -> str | None:
    if (
        getattr(args, "command", None) != "storage"
        or getattr(args, "storage_command", None) != "files"
    ):
        return None
    path = getattr(args, "path", None)
    return f"{PurePosixPath(path).as_posix() if path else args.pvc_name}/"


def _format_component_summary(components: object) -> str:
    if not isinstance(components, list):
        return "Components: none"
    valid_components = [
        component
        for component in components
        if isinstance(component, dict)
        and isinstance(component.get("name"), str)
        and isinstance(component.get("phase"), str)
    ]
    if not valid_components:
        return "Components: none"
    counts: dict[str, int] = {}
    for component in valid_components:
        phase = component["phase"]
        counts[phase] = counts.get(phase, 0) + 1
    summary = ", ".join(
        f"{counts[phase]} {phase}" for phase in _COMPONENT_PHASES if phase in counts
    )
    lines = [f"Component summary: {summary}", "Components:"]
    for component in valid_components:
        phase = component["phase"]
        lines.append(f"  {component['name']}: {phase}")
        if phase == "Succeeded":
            continue
        diagnostics = []
        if reason := component.get("reason"):
            diagnostics.append(f"Reason: {reason}")
        if (exit_code := component.get("exitCode")) is not None:
            diagnostics.append(f"Exit code: {exit_code}")
        if message := component.get("message"):
            diagnostics.append(f"Message: {message}")
        if remediation := component.get("remediation"):
            diagnostics.append(f"Remediation: {remediation}")
        lines.extend(f"    {diagnostic}" for diagnostic in diagnostics)
    return "\n".join(lines)


def _render_run_detail(run: dict) -> None:
    metadata = Table.grid(padding=(0, 1))
    metadata.add_column(style="bold")
    metadata.add_column()
    definition = run.get("definition")
    source = (
        f"{definition['name']} (revision {definition['revision']})"
        if isinstance(definition, dict)
        and isinstance(definition.get("name"), str)
        and isinstance(definition.get("revision"), int)
        else "Ad hoc"
    )
    metadata.add_row("Run ID", run["runId"])
    metadata.add_row("Source", source)
    if isinstance(accepted_at := run.get("acceptedAt"), str):
        metadata.add_row("Accepted at", accepted_at)
    if isinstance(finished_at := run.get("finishedAt"), str):
        metadata.add_row("Finished at", finished_at)
    console.print(Panel.fit(metadata, title=f"Run {run['runId']}: {run['phase']}"))

    if isinstance(accepted_at, str) or isinstance(finished_at, str):
        timeline = Table("Event", "At", title="Timeline")
        if isinstance(accepted_at, str):
            timeline.add_row("Accepted", accepted_at)
        if isinstance(finished_at, str):
            timeline.add_row(str(run["phase"]), finished_at)
        console.print(timeline)

    components = Table("Component", "Phase", "Diagnostics")
    for component in run["components"]:
        if isinstance(component, dict):
            diagnostics = []
            if reason := component.get("reason"):
                diagnostics.append(f"Reason: {reason}")
            if exit_code := component.get("exitCode"):
                diagnostics.append(f"Exit code: {exit_code}")
            if message := component.get("message"):
                diagnostics.append(f"Message: {message}")
            if remediation := component.get("remediation"):
                diagnostics.append(f"Remediation: {remediation}")
            components.add_row(
                str(component.get("name", "")),
                str(component.get("phase", "")),
                "\n".join(diagnostics),
            )
    console.print(components)

    conditions = run.get("conditions")
    if not conditions:
        console.print("Conditions: none")
        return
    condition_table = Table("Condition", "Status", "Diagnostics")
    for condition in conditions:
        if isinstance(condition, dict):
            diagnostics = []
            if reason := condition.get("reason"):
                diagnostics.append(f"Reason: {reason}")
            if message := condition.get("message"):
                diagnostics.append(f"Message: {message}")
            condition_table.add_row(
                str(condition.get("type", "")),
                str(condition.get("status", "")),
                "\n".join(diagnostics),
            )
    console.print(condition_table)


@contextmanager
def _sigint_handler(handler: Callable) -> Iterator[None]:
    previous = signal.signal(signal.SIGINT, handler)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, previous)


async def _prompt(
    client: CustomerControllerClient,
    tenant: str | None = None,
    *,
    billing_client: BillingManagerClient | None = None,
    gsm_status: GSMStatus | None = None,
    command_transport: GSMTransport | None = None,
) -> None:
    parser = _command_parser()
    known_run_ids = set(_cached_ids(tenant, "run"))
    known_build_ids = set(_cached_ids(tenant, "build"))
    session_endpoint = getattr(gsm_status, "url", GROUND)

    def import_hints() -> dict:
        return import_completion.hints(
            session_endpoint,
            import_completion.identity_for_token(getattr(client, "access_token", None)),
        )

    def complete(text: str, state: int) -> str | None:
        line = readline.get_line_buffer()[: readline.get_endidx()]
        imports = _import_prompt_candidates(line, import_hints())
        if imports is not None:
            candidates = [
                text + _completion_suffix(value[len(imports[1]) :], imports[0])
                for value, _ in imports[2]
            ]
        else:
            candidates = _completion_candidates(
                line, text, known_run_ids, known_build_ids
            )
        return candidates[state] if state < len(candidates) else None

    readline.parse_and_bind("set enable-keypad on")
    readline.parse_and_bind("tab: complete")
    readline.set_completer(complete)
    session = None
    if gsm_status is not None:
        from omnicloud_cli.completion import CustomerCompleter

        session = PromptSession(
            completer=CustomerCompleter(
                known_run_ids, known_build_ids, import_hints=import_hints
            ),
            bottom_toolbar=getattr(gsm_status, "formatted_label", gsm_status.label),
            style=TERMINAL_STYLE,
        )

        def update_status():
            if session.app.is_running:
                session.app.invalidate()
            else:
                print(gsm_status.label(), file=sys.stderr)

        gsm_status.invalidate = update_status
    console.print("Connected. Type help for commands, or quit to exit.")
    while True:
        try:
            # Read on the main thread so readline handles Ctrl-C itself. From a
            # worker thread, macOS libedit leaves SIGINT blocked afterwards.
            if session is not None:
                line = await session.prompt_async(
                    prompt_fragments(getattr(gsm_status, "mode", None))
                )
            else:
                with _sigint_handler(signal.default_int_handler):
                    line = input("dphi> ")
        except KeyboardInterrupt:
            print()
            continue
        except EOFError:
            return
        command = line.strip()
        if command:
            readline.add_history(command)
        if command in {"quit", "exit", "q"}:
            return
        if command in {"clear", "c"}:
            console.clear()
            continue
        if command == "h" or command.startswith("h "):
            command = "help" + command[1:]
        if command == "help" or command.startswith("help "):
            help_command = shlex.split(command)
            if len(help_command) == 1:
                parser.print_help()
            elif 2 <= len(help_command) <= 4 and help_command[1] in _COMMANDS:
                try:
                    parser.parse_args([*help_command[1:], "--help"])
                except SystemExit:
                    pass
            else:
                console.print("Use: help [COMMAND]")
            continue
        try:
            words = shlex.split(line)
            if help_args := _interactive_help_arguments(words):
                try:
                    parser.parse_args(help_args)
                except SystemExit:
                    pass
                continue
            args = parser.parse_args(words)
            if args.command == "docs":
                _open_browser(_DOCS_URL)
                continue
            if args.command == "dashboard":
                _open_dashboard(session_endpoint)
                continue
            if args.command == "exec":
                console.print(
                    "run exec must be run directly from a terminal: "
                    "omnicloud-cli run exec RUN-ID"
                )
                continue
            _confirm_delete(args)
            if command_transport is not None:
                command_transport.begin_command()
            command_task = asyncio.create_task(
                _execute(
                    client, args, billing_client=billing_client, progress=console.print
                )
            )
            loop = asyncio.get_running_loop()
            try:
                with _sigint_handler(
                    lambda *_: loop.call_soon_threadsafe(command_task.cancel)
                ):
                    result = await command_task
            except asyncio.CancelledError:
                current = asyncio.current_task()
                if current is not None and current.cancelling():
                    raise
                console.print(
                    "Interrupted. A command that changes state may still have "
                    "taken effect."
                )
                continue
            _remember_run_ids(result, known_run_ids, tenant=tenant)
            _remember_build_ids(result, known_build_ids, tenant=tenant)
            import_completion.remember(
                args, result, session_endpoint, getattr(client, "access_token", None)
            )
            if args.command == "billing":
                _render_billing(result, args, as_json=False)
            else:
                _render(
                    result,
                    as_json=getattr(args, "json", False),
                    detail=args.command == "inspect",
                    history=args.command in {"history", "build-history"},
                    file_tree_root=_file_tree_root(args),
                    storage_action=getattr(args, "storage_command", None),
                )
        except KeyboardInterrupt:
            print("Interrupted. Deletion was not submitted.", file=sys.stderr)
        except (ValueError, RuntimeError, httpx.HTTPError) as error:
            print(_format_error(error), file=sys.stderr)
        except SystemExit as error:
            if error.code != 0:
                console.print("Use: help [COMMAND]")


def _confirm_delete(args: argparse.Namespace) -> None:
    if args.command == "delete-definition":
        resource = "Workload Definition"
        message = (
            f"Delete Workload Definition {args.definition_name!r}? Existing Runs are kept. "
            "Its Storage Volumes are kept."
        )
    elif args.command == "storage" and args.storage_command == "delete":
        resource = "storage"
        message = (
            f"Permanently delete Storage Volume {args.name!r}? No backup or recovery is provided. "
            "Deletion may interrupt uplinks, downlinks, archives, or listings."
        )
    else:
        return
    if args.yes:
        return
    if not sys.stdin.isatty():
        raise RuntimeError(f"Non-interactive {resource} deletion requires --yes")
    print(
        f"{message}\nConfirm deletion [y/N]: ",
        end="",
        file=sys.stderr,
        flush=True,
    )
    try:
        with _sigint_handler(signal.default_int_handler):
            answer = input()
    except EOFError as error:
        raise RuntimeError(
            "Deletion cancelled; no DELETE request was submitted"
        ) from error
    if answer.strip().lower() not in {"y", "yes"}:
        raise RuntimeError("Deletion cancelled; no DELETE request was submitted")


def _open_dashboard(endpoint: str | None = None, dashboard_path: str | None = None) -> None:
    url = endpoint + dashboard_path if endpoint and dashboard_path else _DASHBOARD_URLS.get(endpoint or GROUND)
    if url is None:
        raise ValueError("No dashboard is configured for the selected spacecraft.")
    _open_browser(url)


def _open_browser(url: str) -> None:
    try:
        opened = webbrowser.open_new_tab(url)
    except (OSError, webbrowser.Error):
        opened = False
    if not opened:
        raise ValueError(f"Could not open a browser. Open {url} manually.")


async def _run(args: argparse.Namespace) -> int:
    if args.command == "docs":
        _open_browser(_DOCS_URL)
        return 0
    if args.command == "dashboard":
        _open_dashboard(getattr(args, "gsm_url", None), getattr(args, "dashboard_path", None))
        return 0
    if args.command == "logout":
        async with httpx.AsyncClient(trust_env=False) as client:
            await PublicLogin(client).logout()
        return 0
    if args.command == "activity":
        from omnicloud_cli.activity import list_activity, render_activity

        spacecraft = args.spacecraft
        records = list_activity(spacecraft, all_spacecraft=args.all_spacecraft)
        render_activity(records, as_json=args.json, console=console)
        return 0
    if args.command == "telemetry":
        return await _run_telemetry(args, args)
    _confirm_delete(args)
    if not getattr(args, "gsm_url", None):
        try:
            return await _run_session(args)
        except EOFError:
            return 0
    if args.command == "exec":
        raise ValueError(
            "Interactive terminal access is unavailable through GSM."
        )
    if _follows_run_logs(args) or args.command in {"inspect", "inspect-build"}:
        # A background status poll can leave a DNS lookup running after the read
        # completes. The transport still checks contact before dispatch in REAL.
        return await _run_session(args)
    status = GSMStatus(args.gsm_url, args.mode, ssl.create_default_context())

    # Poll once the session makes a public access token available.
    def report():
        print(status.label(), file=sys.stderr)

    status.invalidate = report
    task = asyncio.create_task(status.run())
    try:
        return await _run_session(args, status)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await status.client.aclose()


async def _run_orbit(
    options, command, *, password=None, render_snapshot=None, authenticator=None
):
    from omnicloud_cli.orbit import OrbitClient, orbital_view

    return await _run_ground_read(
        options,
        command,
        client_factory=OrbitClient,
        view=orbital_view,
        render_snapshot=render_snapshot,
        authenticator=authenticator,
    )


async def _run_telemetry(options, command, **kwargs):
    if command.telemetry_command == "orbit":
        return await _run_orbit(options, command, **kwargs)

    if command.telemetry_command == "watch":
        from omnicloud_cli.telemetry_watch import TelemetryWatch, watch_view

        return await _run_ground_read(
            options,
            command,
            client_factory=TelemetryWatch,
            view=watch_view,
            render_snapshot=None,
            authenticator=kwargs.get("authenticator"),
        )

    from functools import partial

    from omnicloud_cli.customer_telemetry import CustomerTelemetryClient, customer_view

    return await _run_ground_read(
        options,
        command,
        client_factory=partial(
            CustomerTelemetryClient, resource=command.telemetry_command
        ),
        view=customer_view,
        render_snapshot=kwargs.get("render_snapshot"),
        authenticator=kwargs.get("authenticator"),
    )


async def _run_ground_read(
    options, command, *, client_factory, view, render_snapshot, authenticator
):
    endpoint = getattr(options, "gsm_url", None)
    if not endpoint:
        raise ValueError(
            "Ground telemetry requires a GSM --endpoint (or endpoint configuration)."
        )
    stopped = False
    task = asyncio.current_task()

    def stop(*_):
        nonlocal stopped
        if not stopped:
            stopped = True
            task.cancel()

    try:
        async with httpx.AsyncClient(
            verify=ssl.create_default_context(),
            trust_env=False,
            follow_redirects=False,
            timeout=getattr(options, "request_timeout", 120.0),
        ) as http:
            client = client_factory(
                http, endpoint, options.tenant, _setting("CLIENT_ID", "customer-cli")
            )
            with _sigint_handler(stop):
                if authenticator is None:
                    client.auth = PublicLogin(http)
                    await client.auth.authenticate()
                else:
                    client.auth = authenticator
                if not command.watch and render_snapshot is not None:
                    render_snapshot(await client.snapshot())
                else:
                    await view(
                        client,
                        watch=command.watch,
                        as_json=getattr(command, "json", False),
                        console=console,
                    )
    except asyncio.CancelledError:
        if not stopped:
            raise
        task.uncancel()
        if not command.watch:
            raise KeyboardInterrupt from None
    return 0


def _follows_run_logs(args):
    return args.command == "logs" and getattr(args, "follow", False)


async def _run_session(
    args: argparse.Namespace,
    status: GSMStatus | None = None,
    *,
    password: str | None = None,
) -> int:
    if getattr(args, "gsm_url", None) and args.command == "exec":
        raise ValueError(
            "Interactive terminal access is unavailable through GSM."
        )
    if args.command == "exec":
        exec_session.require_terminal(sys.stdin, sys.stdout)
    if getattr(args, "gsm_url", None):
        Console(stderr=True).print(
            Text(mode_text(args.mode), style=f"bold {MODE_COLORS[args.mode]}")
        )
    elif args.command == "billing":
        _check_billing_dns(
            os.environ.get("BILLING_MANAGER_URL", _DEFAULT_BILLING_MANAGER_URL)
        )
    else:
        controller_url = os.environ.get(
            "CUSTOMER_CONTROLLER_URL", _DEFAULT_CONTROLLER_URL
        )
        _check_controller_dns(controller_url)
    if not getattr(args, "gsm_url", None):
        _check_keycloak_dns(_keycloak_token_url())
    tls_context = ssl.create_default_context()
    session_options: dict[str, Any] = {"tls_context": tls_context}
    if password is not None:
        session_options["password"] = password
    command_transport = None
    if getattr(args, "gsm_url", None):
        connection_timeout = args.connection_timeout
        if _follows_run_logs(args):
            connection_timeout = min(connection_timeout or 5, 5)
        command_transport = GSMTransport(
            args.gsm_url,
            args.mode,
            connection_timeout,
            tls_context,
            args.request_timeout,
        )
        session_options.update(
            command_transport=command_transport,
            gsm_url=args.gsm_url,
            mode=args.mode,
            connection_timeout=connection_timeout,
            request_timeout=args.request_timeout,
        )
    recorder = getattr(args, "activity_recorder", None)
    operation = (
        recorder.start(args, mode=args.mode, source="one_shot") if recorder else None
    )
    if operation and command_transport is not None:

        def observe_transport():
            if operation.summary.finished_at is None:
                operation.observe(
                    "waiting_for_contact" if command_transport.waiting else "active"
                )

        command_transport.invalidate = observe_transport
    try:
        if status is not None and args.command is None:
            from omnicloud_cli.command_queue import queue_prompt

            async with _session(
                args.username, args.tenant, **session_options
            ) as clients:
                if status is not None:
                    status.credentials = lambda: (clients[0].access_token, None)
                password = None
                session_options.pop("password", None)
                await queue_prompt(
                    args,
                    status,
                    command_transport,
                    {**session_options, "authenticated_clients": clients},
                )
            return 0
        async with _session(args.username, args.tenant, **session_options) as (
            client,
            billing_client,
        ):
            if args.command == "exec":
                exit_code = await exec_session.run_exec(
                    exec_session.exec_url(
                        controller_url,
                        args.run_id,
                        component=args.component,
                        command=args.exec_command,
                    ),
                    access_token=client.access_token,
                    ssl_context=tls_context,
                )
                if operation:
                    operation.observe("failed" if exit_code else "completed")
                return exit_code
            if status is not None:
                status.credentials = lambda: (client.access_token, None)
            if _follows_run_logs(args):
                from omnicloud_cli.run_log_follow import follow_run_logs

                await follow_run_logs(
                    client,
                    run_id=args.run_id,
                    component=args.component_name,
                    limit=args.limit,
                    as_json=args.json,
                    begin_poll=command_transport.begin_command
                    if command_transport
                    else lambda: None,
                )
                return 0
            # Login has its own wait budget. Idle prompt time consumes none of it.
            if command_transport is not None:
                command_transport.begin_command()
            if args.command is None:
                prompt_options = {}
                if status is not None:
                    prompt_options = {
                        "gsm_status": status,
                        "command_transport": command_transport,
                    }
                await _prompt(
                    client, args.tenant, billing_client=billing_client, **prompt_options
                )
                return 0
            progress = (
                (lambda message: print(message, file=sys.stderr))
                if args.json
                else console.print
            )
            result = await _execute(
                client, args, billing_client=billing_client, progress=progress
            )
            failed_wait = (
                _is_wait_command(args)
                and isinstance(result, dict)
                and result.get("phase") in {"Failed", "Canceled"}
            )
            if operation:
                operation.observe(
                    "failed" if failed_wait else "completed", result=result
                )
            if args.command == "billing":
                _render_billing(result, args, as_json=args.json)
                return 0
            _remember_run_ids(result, set(), tenant=args.tenant)
            _remember_build_ids(result, set(), tenant=args.tenant)
            import_completion.remember(
                args,
                result,
                getattr(args, "gsm_url", None),
                getattr(client, "access_token", None),
            )
            _render(
                result,
                as_json=args.json,
                detail=args.command == "inspect",
                history=args.command in {"history", "build-history"},
                file_tree_root=_file_tree_root(args),
                storage_action=getattr(args, "storage_command", None),
            )
            return int(failed_wait)

    except asyncio.CancelledError:
        if operation and operation.summary.finished_at is None:
            dispatched = (
                command_transport is not None and command_transport.service_started
            )
            operation.observe("unknown" if dispatched else "canceled")
        raise
    except Exception as error:
        if operation and operation.summary.finished_at is None:
            operation.observe("unknown" if has_unknown_outcome(error) else "failed")
        raise
    finally:
        if command_transport is not None:
            await command_transport.aclose()


_SPACECRAFT_ENDPOINTS = {
    "thor-devkit-stable": GROUND,
    "thor-devkit-01": _DEVKIT_GROUND,
}
_DASHBOARD_URLS = {
    GROUND: f"{GROUND}/grafana/",
    _DEVKIT_GROUND: f"{_DEVKIT_GROUND}/grafana/devkit-01/d/ground-overview/satellite-overview",
}
_DOCS_URL = "https://omnisat.dphispace.com/docs"


def _spacecraft_name(endpoint):
    return next(
        (name for name, url in _SPACECRAFT_ENDPOINTS.items() if url == endpoint), None
    )


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate field in trusted spacecraft profiles.")
        result[key] = value
    return result


def _trusted_profile(path: str, selected: str) -> tuple[str, str]:
    """An explicit onboarding file can select additional managed Ground origins."""
    try:
        profiles = json.loads(Path(path).expanduser().read_text(encoding="utf-8"), object_pairs_hook=_unique_fields)
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ValueError("Cannot read trusted spacecraft profiles.") from None
    if not isinstance(profiles, dict) or selected not in profiles:
        raise ValueError("Selected spacecraft is missing from trusted profiles.")
    origins = set(_SPACECRAFT_ENDPOINTS.values())
    for name, profile in profiles.items():
        if (
            name in _SPACECRAFT_ENDPOINTS
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", name)
            or not isinstance(profile, dict)
            or set(profile) != {"endpoint", "dashboard_path"}
        ):
            raise ValueError("Invalid or reserved spacecraft profile.")
        endpoint, dashboard = profile["endpoint"], profile["dashboard_path"]
        if (
            not isinstance(endpoint, str)
            or not re.fullmatch(r"https://ground-[a-z0-9](?:[a-z0-9-]{0,54}[a-z0-9])?\.public\.dphispace\.com", endpoint)
            or endpoint in origins
            or not isinstance(dashboard, str)
            or not re.fullmatch(r"/grafana/(?:[a-zA-Z0-9_-]+/)*[a-zA-Z0-9_-]*", dashboard)
        ):
            raise ValueError("Untrusted or duplicate spacecraft destination.")
        origins.add(endpoint)
    profile = profiles[selected]
    return profile["endpoint"], profile["dashboard_path"]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="OmniCloud customer command-line client",
        epilog=(
            "Examples:\n"
            "  omnicloud-cli\n"
            "  omnicloud-cli --json workload list\n"
            "  omnicloud-cli billing plan\n"
            "  omnicloud-cli run logs RUN-ID --limit 100\n"
            "\n"
            "Interactive: omit COMMAND to keep one authenticated session.\n"
            "Interactive shell commands: help [COMMAND], clear, quit, exit.\n"
            "The client uses https://ground.public.dphispace.com by default."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--config", help="JSON configuration file")
    target = parser.add_mutually_exclusive_group()
    parser.add_argument("--trusted-profiles", metavar="PATH", help="Additional spacecraft profiles from onboarding (requires --spacecraft)")
    target.add_argument("--spacecraft", help="Select a packaged spacecraft (" + ", ".join(_SPACECRAFT_ENDPOINTS) + ") or a trusted profile")
    target.add_argument(
        "--endpoint",
        dest="gsm_url",
        help="OmniCloud service URL (default: https://ground.public.dphispace.com)",
    )
    target.add_argument("--gsm-url", dest="gsm_url", help=argparse.SUPPRESS)
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--mode", choices=("dev", "real"))
    mode_group.add_argument("--dev", dest="mode", action="store_const", const="dev")
    parser.add_argument("--error-policy", choices=("fail", "continue"))
    parser.add_argument("--layout", choices=("right",))
    parser.add_argument("--connection-timeout", type=_positive_float)
    parser.add_argument("--request-timeout", type=_positive_float)
    parser.add_argument(
        "--json", action="store_true", help="Print one-shot results as JSON"
    )
    parser.add_argument(
        "--no-activity",
        action="store_true",
        help="Skip recording local operation history",
    )
    commands = _add_command_parsers(parser, required=False)
    activity = commands.add_parser("activity", help="Inspect local operation history")
    activity_commands = activity.add_subparsers(dest="activity_action", required=True)
    listing = activity_commands.add_parser(
        "list", help="List active and recent local operations"
    )
    listing.add_argument(
        "--all-spacecraft",
        action="store_true",
        help="Include operations for every spacecraft",
    )
    commands.add_parser("logout", help="Revoke the saved public sign-in")
    return parser


def main() -> None:
    parser = _parser()
    argcomplete.autocomplete(parser)
    try:
        args = sys.argv[1:]
        if "--help" in args or "-h" in args:
            parser.parse_args(args)
        config_parser = argparse.ArgumentParser(add_help=False)
        config_parser.add_argument("--config")
        config_arg, _ = config_parser.parse_known_args(args)
        path = (
            Path(config_arg.config).expanduser()
            if config_arg.config
            else Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
            / "omnisat/config.json"
        )
        config = json.loads(path.read_text()) if path.exists() else {}
        if config_arg.config and not path.exists():
            raise ValueError(f"Configuration file not found: {path}")
        if not isinstance(config, dict):
            raise ValueError("Configuration must be a JSON object.")
        allowed = {
            "layout",
            "gsm_url",
            "endpoint",
            "username",
            "tenant",
            "mode",
            "error_policy",
            "connection_timeout",
            "request_timeout",
        }
        if set(config) - allowed:
            raise ValueError(
                "Unknown configuration keys: "
                + ", ".join(sorted(set(config) - allowed))
            )
        for key in (
            "endpoint",
            "gsm_url",
            "username",
            "tenant",
            "mode",
            "error_policy",
        ):
            if key in config and (not isinstance(config[key], str) or not config[key]):
                raise ValueError(f"Configuration {key} must be a nonempty string.")
        if config.get("mode") == "realistic":
            raise ValueError("Update the configuration mode from realistic to real.")
        if config.get("mode", "real") not in ("dev", "real"):
            raise ValueError("Configuration mode must be dev or real.")
        if config.get("error_policy", "continue") not in ("fail", "continue"):
            raise ValueError("Configuration error_policy must be fail or continue.")
        if config.get("layout", "right") != "right":
            raise ValueError("Configuration layout must be right.")
        timeout = config.get("connection_timeout")
        if timeout is not None and (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not 0 < timeout < float("inf")
        ):
            raise ValueError(
                "Configuration connection_timeout must be null or a positive number."
            )
        request_timeout = config.get("request_timeout", 120.0)
        if (
            isinstance(request_timeout, bool)
            or not isinstance(request_timeout, (int, float))
            or not 0 < request_timeout < float("inf")
        ):
            raise ValueError("Configuration request_timeout must be a positive number.")
        parsed = parser.parse_args(args)
        parsed.username = parsed.tenant = None
        parsed.insecure = False
        endpoint = (
            parsed.gsm_url or config.get("endpoint") or config.get("gsm_url") or GROUND
        )
        if not parsed.gsm_url and endpoint == "https://ground.dphispace.com":
            endpoint = GROUND
        parsed.dashboard_path = None
        if parsed.trusted_profiles is not None:
            if not parsed.spacecraft:
                parser.error("--trusted-profiles requires --spacecraft")
            endpoint, parsed.dashboard_path = _trusted_profile(parsed.trusted_profiles, parsed.spacecraft)
        else:
            if parsed.spacecraft is not None:
                if parsed.spacecraft not in _SPACECRAFT_ENDPOINTS:
                    parser.error("Unknown spacecraft. Select a packaged or trusted profile.")
                endpoint = _SPACECRAFT_ENDPOINTS[parsed.spacecraft]
            endpoint = endpoint.rstrip("/")
            parsed.spacecraft = _spacecraft_name(endpoint)
            if not parsed.spacecraft:
                raise ValueError(
                    "Customer sign-in requires "
                    + GROUND
                    + " or another reviewed spacecraft endpoint."
                )
        parsed.gsm_url = endpoint
        parsed.mode = parsed.mode or config.get("mode", "real")
        parsed.layout = parsed.layout or config.get("layout", "right")
        parsed.error_policy = parsed.error_policy or config.get(
            "error_policy", "continue"
        )
        parsed.connection_timeout = parsed.connection_timeout or timeout
        parsed.request_timeout = parsed.request_timeout or request_timeout
        if (
            parsed.command is None
            and not parsed.json
            and not os.environ.get("_ARGCOMPLETE")
            and sys.stdin.isatty()
            and sys.stdout.isatty()
        ):
            show_upstream_notice()
        recorder = None
        if not parsed.no_activity:
            from omnicloud_cli.activity import ActivityRecorder, operation_name

            if parsed.command is None or operation_name(parsed):
                recorder = ActivityRecorder(parsed.spacecraft)
                parsed.activity_recorder = recorder
        try:
            exit_code = asyncio.run(_run(parsed))
        finally:
            if recorder is not None:
                recorder.close()
        if exit_code:
            parser.exit(exit_code)
    except (httpx.HTTPError, RuntimeError, ValueError) as error:
        parser.exit(1, f"{_format_error(error)}\n")
    except KeyboardInterrupt:
        parser.exit(130)


if __name__ == "__main__":
    main()
