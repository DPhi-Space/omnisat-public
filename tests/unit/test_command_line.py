import argparse
import asyncio
import io
import json
import os
import signal
import time
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from rich.console import Console

from omnicloud_cli import command_line


@pytest.mark.parametrize(
    ("size", "expected"),
    [(7, "7 B"), (1024, "1.0 KB"), (1024**2, "1.0 MB"), (1024**3, "1.0 GB")],
)
def test_file_sizes_use_simple_binary_units(size: int, expected: str):
    assert command_line._format_file_size(size) == expected


def test_customer_cli_command_grammar_and_aliases():
    parser = command_line._command_parser()
    assert parser.prog == "omnicloud-cli"
    assert parser.parse_args(["wl", "list"]).command == "list"
    assert parser.parse_args(["r", "create", "workload.yaml"]).command == "run"
    assert parser.parse_args(["b", "create", "build.yaml"]).command == "build"
    assert parser.parse_args(["s", "list"]).command == "storage"
    assert parser.parse_args(["i", "list"]).command == "images"
    assert parser.parse_args(["bl", "plan"]).command == "billing"
    with pytest.raises(SystemExit):
        parser.parse_args(["tenant", "list"])


def test_billing_command_grammar_help_and_completion():
    parser = command_line._command_parser()
    assert (
        parser.parse_args(["billing", "control", "get"]).billing_resource == "control"
    )
    assert parser.parse_args(["billing", "plan"]).billing_action is None
    usage = parser.parse_args(
        [
            "bl",
            "usage",
            "--compute",
            "--storage",
            "--enrollment",
            "--phase",
            "active",
            "--phase",
            "released",
        ]
    )
    assert usage.command == "billing"
    assert usage.compute and usage.storage and usage.enrollment
    assert usage.phase == ["active", "released"]
    assert (
        parser.parse_args(["billing", "statement", "current"]).billing_action
        == "current"
    )
    listing = parser.parse_args(
        ["billing", "statement", "list", "--limit", "10", "--cursor", "next"]
    )
    assert (listing.limit, listing.cursor) == (10, "next")
    assert (
        parser.parse_args(["billing", "statement", "get", "s-1"]).statement_id == "s-1"
    )
    with pytest.raises(SystemExit):
        parser.parse_args(["billing", "plan", "get"])
    with pytest.raises(SystemExit):
        parser.parse_args(["billing", "usage", "current"])
    with pytest.raises(SystemExit):
        parser.parse_args(["billing", "usage", "--phase", "unknown"])
    with pytest.raises(SystemExit):
        parser.parse_args(["billing", "statement", "list", "--limit", "101"])
    assert command_line._interactive_help_arguments(
        ["billing", "statement", "get"]
    ) == [
        "billing",
        "statement",
        "get",
        "--help",
    ]
    assert command_line._interactive_help_arguments(["billing", "plan"]) is None
    assert command_line._interactive_help_arguments(["bl", "usage", "help"]) == [
        "bl",
        "usage",
        "--help",
    ]
    assert command_line._completion_candidates("billing ", "", set()) == [
        "control",
        "c",
        "plan",
        "p",
        "usage",
        "u",
        "statement",
        "s",
    ]
    assert command_line._completion_candidates("billing statement ", "", set()) == [
        "list",
        "l",
        "get",
        "g",
        "current",
        "c",
        "history",
        "h",
    ]
    assert command_line._completion_candidates("bl usage --", "--", set()) == [
        "--verbose",
        "--compute",
        "--storage",
        "--enrollment",
        "--phase",
    ]
    assert command_line._completion_candidates("billing usage --phase ", "", set()) == [
        "active",
        "released",
        "release_missing",
    ]


@pytest.mark.asyncio
async def test_billing_commands_dispatch_without_a_tenant_argument():
    class Billing:
        async def get_control(self):
            return {"kind": "control"}

        async def get_plan(self):
            return {"kind": "plan"}

        async def get_current_usage(self):
            return {"kind": "usage"}

        async def get_current_statement(self):
            return {"kind": "current-statement"}

        async def list_statements(self, *, limit, cursor):
            return {"kind": "list", "limit": limit, "cursor": cursor}

        async def get_statement(self, statement_id):
            return {"kind": "detail", "id": statement_id}

    billing = Billing()
    parser = command_line._command_parser()
    cases = (
        (["billing", "control", "get"], {"kind": "control"}),
        (["billing", "plan"], {"kind": "plan"}),
        (["bl", "usage"], {"kind": "usage"}),
        (
            ["billing", "statement", "current"],
            {"kind": "current-statement"},
        ),
        (
            ["billing", "statement", "list", "--limit", "2", "--cursor", "next"],
            {"kind": "list", "limit": 2, "cursor": "next"},
        ),
        (["billing", "statement", "get", "s-1"], {"kind": "detail", "id": "s-1"}),
    )
    for words, expected in cases:
        assert (
            await command_line._execute(
                object(), parser.parse_args(words), billing_client=billing
            )
            == expected
        )


@pytest.mark.asyncio
async def test_billing_usage_enrollment_wraps_both_raw_responses():
    class Billing:
        async def get_current_usage(self):
            return {"tenantId": "tenant-a", "meters": []}

        async def get_plan(self):
            return {"tenantId": "tenant-a", "planName": "standard"}

    args = command_line._command_parser().parse_args(
        ["billing", "usage", "--enrollment"]
    )

    assert await command_line._execute(
        object(),
        args,
        billing_client=Billing(),  # type: ignore[arg-type]
    ) == {
        "usage": {"tenantId": "tenant-a", "meters": []},
        "enrollment": {"tenantId": "tenant-a", "planName": "standard"},
    }


def test_billing_rich_output_formats_decimals_and_json_preserves_precision(monkeypatch):
    output = io.StringIO()
    monkeypatch.setattr(
        command_line, "console", Console(file=output, force_terminal=False)
    )
    args = command_line._command_parser().parse_args(["billing", "usage"])
    result = {"meters": [{"overageQuantity": "0.000000000000000001"}]}

    command_line._render_billing(result, args, as_json=False)
    assert "Billing Manager" in output.getvalue()
    assert "0.00" in output.getvalue()
    assert "0.000000000000000001" not in output.getvalue()
    output.seek(0)
    output.truncate()
    command_line._render_billing(result, args, as_json=True)
    assert '"0.000000000000000001"' in output.getvalue()


def test_billing_usage_separates_monthly_usage_from_overage(monkeypatch):
    output = io.StringIO()
    monkeypatch.setattr(
        command_line, "console", Console(file=output, force_terminal=False, width=180)
    )
    args = command_line._command_parser().parse_args(["billing", "usage"])
    result = {
        "tenantId": "tenant-a",
        "evidenceWatermark": "2026-09-30T10:00:00Z",
        "meters": [
            {
                "meter": "cpu",
                "resourceClass": None,
                "unit": "core_hour",
                "includedQuantity": "24.6486",
                "observedQuantity": "25.126",
                "includedUsedQuantity": "24.6486",
                "remainingIncludedQuantity": "0",
                "overageQuantity": "0.4764",
                "overageEnabled": True,
                "overageLimitQuantity": "1",
                "remainingOverageQuantity": "0.5236",
            }
        ],
        "computeReservations": [{"reservationId": "pod-1", "status": "active"}],
        "storageReservations": [{"reservationId": "volume-1", "status": "active"}],
    }

    command_line._render_billing(result, args, as_json=False)

    monthly, overage = output.getvalue().split("Resource Overage")
    assert "Monthly Usage" in monthly
    assert "Included" in monthly
    assert "Observed" in monthly
    assert "Included Quantity" not in monthly
    assert "Observed Quantity" not in monthly
    assert "Included Used" not in monthly
    assert "Remaining Included" in monthly
    assert "Price Per Unit" not in monthly
    assert "Overage" in overage
    assert "Overage Quantity" not in overage
    assert "Allowance" in overage
    assert "Remaining Overage" in overage
    assert "Charge" not in overage
    assert "Included" not in overage
    assert "25.13" in monthly
    assert "0.48" in overage
    assert "0.52" in overage
    assert "Tenant Id" not in output.getvalue()
    assert "Evidence Watermark" not in output.getvalue()
    assert "Compute Reservations" not in output.getvalue()
    assert "Storage Reservations" not in output.getvalue()


def test_billing_usage_verbose_restores_metadata_and_reservations(monkeypatch):
    output = io.StringIO()
    monkeypatch.setattr(
        command_line, "console", Console(file=output, force_terminal=False, width=240)
    )
    args = command_line._command_parser().parse_args(["billing", "usage", "--verbose"])
    result = {
        "tenantId": "tenant-a",
        "evidenceWatermark": "2026-09-30T10:00:00Z",
        "meters": [],
        "computeReservations": [
            {
                "reservationId": "pod-1",
                "status": "active",
                "allocations": {"cpuCores": "2"},
                "roundedDurationMinutes": 15,
            }
        ],
        "storageReservations": [{"reservationId": "volume-1", "status": "released"}],
    }

    command_line._render_billing(result, args, as_json=False)

    rendered = output.getvalue()
    assert "Tenant Id" in rendered and "tenant-a" in rendered
    assert "Evidence Watermark" in rendered
    assert "Monthly Usage" in rendered and "Resource Overage" in rendered
    assert "Compute Reservations" in rendered and "pod-1" in rendered
    assert "Duration" in rendered and "(min)" in rendered
    assert "GPU" in rendered and "Accesses" in rendered
    assert "Rounded Duration Minutes" not in rendered
    assert "Storage Reservations" in rendered and "volume-1" in rendered


@pytest.mark.parametrize(
    ("flags", "show_compute", "show_storage"),
    [
        ([], True, False),
        (["--storage"], False, True),
        (["--storage", "--enrollment"], False, True),
        (["--compute", "--storage"], False, True),
        (["--verbose", "--storage"], False, True),
    ],
)
def test_billing_usage_phase_filters_requested_reservations(
    monkeypatch, flags, show_compute, show_storage
):
    output = io.StringIO()
    monkeypatch.setattr(
        command_line, "console", Console(file=output, force_terminal=False, width=240)
    )
    args = command_line._command_parser().parse_args(
        ["billing", "usage", *flags, "--phase", "released"]
    )
    result = {
        "meters": [],
        "computeReservations": [
            {"reservationId": "compute-active", "status": "active"},
            {"reservationId": "compute-released", "status": "released"},
        ],
        "storageReservations": [
            {"reservationId": "storage-active", "status": "active"},
            {"reservationId": "storage-released", "status": "released"},
        ],
    }

    if args.enrollment:
        result = {"enrollment": {"tenantId": "tenant-a"}, "usage": result}

    command_line._render_billing(result, args, as_json=False)

    rendered = output.getvalue()
    if "--storage" in flags:
        assert "Monthly Usage" not in rendered
        assert "Resource Overage" not in rendered
        assert "Details" not in rendered
    assert ("Compute Reservations" in rendered) is show_compute
    assert ("compute-released"[:12] in rendered) is show_compute
    assert "compute-active"[:12] not in rendered
    assert ("Storage Reservations" in rendered) is show_storage
    assert ("storage-released"[:12] in rendered) is show_storage
    assert "storage-active"[:12] not in rendered


def test_billing_usage_enrollment_renders_before_usage_and_json_stays_raw(monkeypatch):
    output = io.StringIO()
    monkeypatch.setattr(
        command_line, "console", Console(file=output, force_terminal=False, width=180)
    )
    args = command_line._command_parser().parse_args(
        ["billing", "usage", "--enrollment", "--compute"]
    )
    result = {
        "usage": {
            "tenantId": "usage-tenant",
            "meters": [],
            "computeReservations": [],
        },
        "enrollment": {"tenantId": "enrollment-tenant", "planName": "standard"},
    }

    command_line._render_billing(result, args, as_json=False)
    rendered = output.getvalue()
    assert rendered.index("Tenant Enrollment") < rendered.index("Current Usage")
    assert "enrollment-tenant" not in rendered
    assert "Details" not in rendered
    assert "usage-tenant" not in rendered

    output.seek(0)
    output.truncate()
    command_line._render_billing(result, args, as_json=True)
    rendered_json = output.getvalue()
    assert '"usage"' in rendered_json and '"enrollment"' in rendered_json
    assert "usage-tenant" in rendered_json


@pytest.mark.parametrize("verbose", [False, True])
def test_billing_plan_output_uses_tables(monkeypatch, verbose):
    output = io.StringIO()
    monkeypatch.setattr(
        command_line, "console", Console(file=output, force_terminal=False, width=180)
    )
    args = command_line._command_parser().parse_args(
        ["billing", "plan", *(["--verbose"] if verbose else [])]
    )
    result = {
        "tenantId": "tenant-a",
        "currency": "USD",
        "initialPeriod": {
            "startsAt": "2026-09-01T00:00:00Z",
            "prorationFactor": "0.25",
        },
        "meterTerms": [
            {
                "meter": "gpu",
                "resourceClass": "thor-gpu",
                "planVersionId": "7367212a-b808-4ab4-a547-4f11aa6fc48d",
                "unit": "capacity_unit_hour",
                "includedQuantity": "10.126",
                "capacityLimit": "1",
                "observedQuantity": "1.614445123456789",
                "overageEnabled": True,
            }
        ],
    }

    command_line._render_billing(result, args, as_json=False)

    rendered = output.getvalue()
    assert "Billing Manager · Billing Plan" in rendered
    assert ("Details" in rendered) is verbose
    assert ("Tenant Id" in rendered) is verbose
    assert "Initial Period" in rendered
    assert "Proration Factor" in rendered
    assert "Meter Terms" in rendered
    assert "Resource Class" in rendered
    assert "thor-gpu" in rendered
    assert "Yes" in rendered
    assert "├──" not in rendered
    assert "10.13" in rendered
    assert "1 GPU accesses" in rendered
    assert "1.61" in rendered
    assert "7367212a-b808-4ab4-a547-4f11aa6fc48d" in rendered
    assert "2026-09-01 00:00Z" in rendered


@pytest.mark.parametrize("verbose", [False, True])
def test_current_statement_renders_reservations_uncertainty_and_allowances(
    monkeypatch, verbose
):
    output = io.StringIO()
    monkeypatch.setattr(
        command_line, "console", Console(file=output, force_terminal=False, width=240)
    )
    args = command_line._command_parser().parse_args(
        ["billing", "statement", "current", *(["--verbose"] if verbose else [])]
    )
    result = {
        "tenantId": "tenant-a",
        "meters": [
            {
                "meter": "memory",
                "resourceClass": None,
                "unit": "gibibyte_hour",
                "includedQuantity": "0",
                "observedQuantity": "120",
                "includedUsedQuantity": "0",
                "remainingIncludedQuantity": "0",
                "overageQuantity": "120",
                "overageEnabled": True,
                "overageLimitQuantity": None,
                "remainingOverageQuantity": None,
            }
        ],
        "computeReservations": [
            {
                "reservationId": "7367212a-b808-4ab4-a547-4f11aa6fc48d",
                "sourceKind": "workload-run",
                "sourceId": "run-1",
                "component": "processor",
                "status": "active",
                "lastConfirmedAt": "2026-09-29T10:00:00Z",
                "estimatedThroughAt": "2026-09-29T10:15:00Z",
                "uncertain": True,
                "allocations": {
                    "cpuCores": "2",
                    "memoryGib": "4",
                    "gpuAccesses": 1,
                },
                "roundedDurationMinutes": 15,
                "corrections": [{"reason": "confirmed by operator"}],
            }
        ],
        "storageReservations": [
            {
                "reservationId": "volume-1",
                "volumeName": "default",
                "status": "active",
                "provisionedGib": "5",
                "elapsedHours": "24",
                "observedQuantity": "120",
                "provisionedAt": "2026-09-28T10:00:00Z",
                "lastObservedAt": "2026-09-29T10:00:00Z",
                "releasedAt": None,
            }
        ],
    }

    command_line._render_billing(result, args, as_json=False)

    rendered = output.getvalue()
    assert "Billing Manager · Current Usage Statement" in rendered
    assert "Monthly Usage" in rendered and "Resource Overage" in rendered
    assert "Compute Reservations" in rendered and "Storage Reservations" in rendered
    assert "Uncertain" in rendered and "Yes" in rendered
    assert "CPU" in rendered and "Cores" in rendered and "2.00" in rendered
    assert "Memory" in rendered and "GiB" in rendered
    assert "2026-09-29 10:15Z" in rendered
    assert "2026-09-29T10:15:00Z" not in rendered
    assert "Provisioned Gib" in rendered and "5.00" in rendered
    assert ("Details" in rendered) is verbose
    assert "Unlimited" in rendered
    assert "Total Charge" not in rendered
    assert "confirmed by operator" in rendered
    assert "7367212a-b80" in rendered
    assert "7367212a-b808-4ab4-a547-4f11aa6fc48d" not in rendered


def test_empty_billing_statement_list_uses_table(monkeypatch):
    output = io.StringIO()
    monkeypatch.setattr(
        command_line, "console", Console(file=output, force_terminal=False)
    )
    args = command_line._command_parser().parse_args(["billing", "statement", "list"])

    command_line._render_billing({"items": [], "nextCursor": None}, args, as_json=False)

    rendered = output.getvalue()
    assert "Usage Statements" in rendered
    assert "Details" not in rendered
    assert "Next Cursor" not in rendered
    assert "Items" in rendered
    assert "(empty)" in rendered


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("billing control get --verbose", "control-data"),
        ("billing plan --verbose", "plan-data"),
        ("bl usage", "Current Usage"),
        ("billing statement current --verbose", "current-statement-data"),
        ("billing statement list --verbose", "statement-list-data"),
        ("billing statement get statement-1 --verbose", "statement-data"),
    ],
)
async def test_interactive_billing_command_fetches_data(
    monkeypatch, capsys, line: str, expected: str
):
    output = io.StringIO()
    monkeypatch.setattr(
        command_line, "console", Console(file=output, force_terminal=False)
    )
    commands = iter((line, "quit"))
    monkeypatch.setattr("builtins.input", lambda _: next(commands))
    monkeypatch.setattr(command_line.readline, "parse_and_bind", lambda _: None)
    monkeypatch.setattr(command_line.readline, "set_completer", lambda _: None)

    class Billing:
        async def get_control(self):
            return {"value": "control-data"}

        async def get_plan(self):
            return {"value": "plan-data"}

        async def get_current_usage(self):
            return {"value": "usage-data"}

        async def get_current_statement(self):
            return {"value": "current-statement-data"}

        async def list_statements(self, *, limit, cursor):
            return {"value": "statement-list-data"}

        async def get_statement(self, statement_id):
            assert statement_id == "statement-1"
            return {"value": "statement-data"}

    await command_line._prompt(object(), billing_client=Billing())

    assert expected in output.getvalue()
    assert "usage: omnicloud-cli" not in capsys.readouterr().out


def _interactive_shell(monkeypatch, lines):
    output = io.StringIO()
    monkeypatch.setattr(
        command_line, "console", Console(file=output, force_terminal=False)
    )
    commands = iter(lines)
    monkeypatch.setattr("builtins.input", lambda _: next(commands)())
    monkeypatch.setattr(command_line.readline, "parse_and_bind", lambda _: None)
    monkeypatch.setattr(command_line.readline, "set_completer", lambda _: None)
    return output


async def test_interrupt_cancels_running_command_and_returns_to_prompt(monkeypatch):
    output = _interactive_shell(
        monkeypatch,
        (lambda: "run wait run-1", lambda: "run get run-1", lambda: "quit"),
    )

    class Client:
        waits = 0

        async def get_run(self, run_id):
            if self.waits == 0:
                self.waits += 1
                os.kill(os.getpid(), signal.SIGINT)
                await asyncio.sleep(60)
            return {"name": run_id, "phase": "Succeeded"}

    previous = signal.getsignal(signal.SIGINT)

    await asyncio.wait_for(command_line._prompt(Client()), timeout=5)

    assert "Interrupted." in output.getvalue()
    assert "Succeeded" in output.getvalue()
    assert signal.getsignal(signal.SIGINT) is previous


async def test_interrupt_at_idle_prompt_discards_line_and_keeps_shell_open(
    monkeypatch,
):
    def interrupt():
        os.kill(os.getpid(), signal.SIGINT)
        time.sleep(1)
        raise AssertionError("Ctrl-C did not interrupt input")

    _interactive_shell(monkeypatch, (interrupt, lambda: "quit"))

    await asyncio.wait_for(command_line._prompt(object()), timeout=5)


async def test_cancelling_the_shell_during_a_command_propagates(monkeypatch):
    output = _interactive_shell(monkeypatch, (lambda: "run wait run-1",))
    started = asyncio.Event()

    class Client:
        async def get_run(self, run_id):
            started.set()
            await asyncio.sleep(60)

    shell = asyncio.create_task(command_line._prompt(Client()))
    await started.wait()
    shell.cancel()

    with pytest.raises(asyncio.CancelledError):
        await shell
    assert "Interrupted." not in output.getvalue()


def test_one_shot_interrupt_exits_quietly(monkeypatch):
    async def interrupted(_args):
        raise KeyboardInterrupt

    monkeypatch.setattr(command_line, "_run", interrupted)
    monkeypatch.setattr("sys.argv", ["omnicloud-cli", "run", "wait", "r"])

    with pytest.raises(SystemExit) as exit_info:
        command_line.main()

    assert exit_info.value.code == 130


@pytest.mark.asyncio
async def test_cli_session_uses_public_gateway_defaults(monkeypatch):
    clients = []

    class HttpClient:
        def __init__(self, *, base_url=None, **_):
            clients.append(base_url)
            self.event_hooks = {"request": []}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

    class Authenticator:
        def __init__(self, http):
            self.tokens = SimpleNamespace(access_token="public-token")

        async def authenticate(self):
            return self.tokens

    monkeypatch.setattr(command_line.httpx, "AsyncClient", HttpClient)
    monkeypatch.setattr(command_line, "PublicLogin", Authenticator)
    ground = command_line.GROUND
    async with command_line._session(None, None, gsm_url=ground) as (client, billing):
        assert client._access_token == billing._access_token == "public-token"
        assert client._downlink_base_url == ground + "/downlink"

    assert ground + "/customer-controller/" in clients
    assert ground + "/billing-manager/" in clients


def test_storage_and_lifecycle_commands_parse_customer_inputs():
    parser = command_line._command_parser()
    upload = parser.parse_args(
        ["storage", "uplink", "data", "input.bin", "mission/input.bin"]
    )
    listing = parser.parse_args(["s", "files", "data", "mission", "--depth", "2"])
    run = parser.parse_args(["run", "wait", "run-123", "--interval", "1"])
    build = parser.parse_args(["build", "logs", "build-123", "--limit", "20"])

    assert str(upload.local_path) == "input.bin"
    assert upload.remote_path == "mission/input.bin"
    assert (listing.path, listing.depth, listing.breadth_first) == ("mission", 2, True)
    assert (run.resource, run.resource_id, run.interval) == ("run", "run-123", 1.0)
    assert (build.build_id, build.limit) == ("build-123", 20)


def test_phase_choices_and_limits_are_validated_before_authentication():
    parser = command_line._command_parser()
    assert parser.parse_args(["run", "list", "--phase", "Completing"]).phase == [
        "Completing"
    ]
    with pytest.raises(SystemExit):
        parser.parse_args(["build", "list", "--phase", "Completing"])
    with pytest.raises(SystemExit):
        parser.parse_args(["run", "logs", "run-123", "--limit", "1001"])


def test_manifest_parsers_accept_valid_documents_and_reject_invalid_ones(tmp_path):
    workload = tmp_path / "workload.yaml"
    build = tmp_path / "build.yaml"
    workload.write_text("spec:\n  components: []\n")
    build.write_text("volume: default\n")

    assert command_line._workload_spec(workload) == {"components": []}
    assert command_line._build_request(build) == {"volume": "default"}
    workload.write_text("components: []\n")
    with pytest.raises(ValueError, match="top-level spec"):
        command_line._workload_spec(workload)


def test_completion_remembers_customer_run_and_build_ids():
    run_ids: set[str] = set()
    build_ids: set[str] = set()
    command_line._remember_run_ids({"runs": [{"runId": "run-123"}]}, run_ids)
    command_line._remember_build_ids({"build": {"buildId": "build-123"}}, build_ids)

    assert command_line._completion_candidates("run logs r", "r", run_ids) == [
        "run-123"
    ]
    assert command_line._completion_candidates(
        "build wait b", "b", set(), build_ids
    ) == ["build-123"]


def test_completion_cache_is_scoped_to_a_customer_tenant(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    command_line._cache_ids("tenant-a", "run", {"run-123"})
    command_line._cache_ids("tenant-b", "run", {"run-456"})

    assert command_line._cached_ids("tenant-a", "run") == ["run-123"]
    assert command_line._cached_ids("tenant-b", "run") == ["run-456"]


@pytest.mark.asyncio
async def test_wait_reports_phase_changes_and_returns_terminal_response(monkeypatch):
    responses = iter(
        [
            {"phase": "Pending"},
            {"phase": "Running"},
            {"phase": "Succeeded"},
        ]
    )
    progress: list[str] = []

    class Client:
        async def get_run(self, _: str) -> dict:
            return next(responses)

    async def no_delay(_: float) -> None:
        return None

    monkeypatch.setattr(asyncio, "sleep", no_delay)
    result = await command_line._wait_for_terminal(
        Client(),  # type: ignore[arg-type]
        resource="run",
        resource_id="run-123",
        timeout=1,
        interval=0.01,
        progress=progress.append,
    )

    assert result["phase"] == "Succeeded"
    assert progress == [
        "Run run-123: Pending",
        "Run run-123: Running",
        "Run run-123: Succeeded",
    ]


@pytest.mark.asyncio
async def test_wait_raises_a_timeout_without_a_terminal_phase(monkeypatch):
    class Client:
        async def get_build(self, _: str) -> dict:
            return {"phase": "Pending"}

    async def no_delay(_: float) -> None:
        return None

    monotonic = iter((0.0, 0.0))
    monkeypatch.setattr(asyncio, "sleep", no_delay)
    monkeypatch.setattr(command_line.time, "monotonic", lambda: next(monotonic, 2.0))

    with pytest.raises(command_line.WaitTimeoutError, match="Build build-123"):
        await command_line._wait_for_terminal(
            Client(),  # type: ignore[arg-type]
            resource="build",
            resource_id="build-123",
            timeout=1,
            interval=0.01,
            progress=None,
        )


def test_error_formatting_includes_safe_http_diagnostics():
    response = httpx.Response(
        503,
        json={
            "detail": "Unavailable",
            "error_code": "http_503",
            "correlation_id": "abc",
        },
        request=httpx.Request(
            "GET", "https://api.dphi.space/customer-controller/api/v1/workloads"
        ),
    )
    error = httpx.HTTPStatusError(
        "request failed", request=response.request, response=response
    )

    assert command_line._format_error(error) == (
        "Error [HTTPStatusError]: Unavailable\n"
        "Request: GET https://api.dphi.space/customer-controller/api/v1/workloads\n"
        "Response: 503 Service Unavailable\n"
        "Error code: http_503\n"
        "Correlation ID: abc"
    )


def test_ground_request_id_is_reported_only_in_canonical_form():
    request = httpx.Request("GET", "https://ground.example/gsm/status")
    response = httpx.Response(503, request=request)
    error = httpx.HTTPStatusError("request failed", request=request, response=response)
    response.headers["X-Request-ID"] = "a" * 32

    assert "GSM request ID: " + "a" * 32 in command_line._format_error(error)

    response.headers["X-Request-ID"] = "untrusted"
    assert "GSM request ID" not in command_line._format_error(error)


def test_ground_diagnostics_find_a_wrapped_dns_failure():
    import socket

    error = httpx.ConnectError("connection unavailable")
    error.__cause__ = socket.gaierror("lookup failed")
    assert "Local diagnostic: DNS lookup failed" in command_line._format_error(error)


@pytest.mark.asyncio
async def test_gateway_dns_failure_does_not_start_a_customer_session(monkeypatch):
    monkeypatch.setattr(
        command_line.socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(command_line.socket.gaierror()),
    )
    monkeypatch.setattr(
        command_line,
        "_session",
        lambda *_: pytest.fail("authentication must not start when DNS is unavailable"),
    )

    with pytest.raises(RuntimeError, match="public DNS"):
        await command_line._run(
            SimpleNamespace(username="alice", tenant="tenant-a", command="list")
        )


STORAGE_CASES = [
    (["create", "datasets", "1536Mi"], "create", ("datasets", "1536Mi"), {}),
    (["get", "datasets"], "get", ("datasets",), {}),
    (["list"], "list", (), {"limit": None, "cursor": None}),
    (
        ["list", "--limit", "1", "--cursor", "opaque+/="],
        "list",
        (),
        {"limit": 1, "cursor": "opaque+/="},
    ),
    (["summary"], "summary", (), {}),
    (["delete", "datasets"], "delete", ("datasets",), {}),
]


@pytest.fixture
def storage_results():
    volume = {
        "name": "datasets",
        "phase": "Pending",
        "requestedSize": "1536Mi",
        "capacity": None,
        "storageClass": None,
        "ownership": "customer",
        "deleting": False,
        "createdAt": "2026-10-01T00:00:00Z",
        "directoryName": None,
        "accessPhase": None,
        "futureField": {"preserve": [None, False, 123]},
    }
    return {
        "create": volume,
        "get": volume,
        "list": {"items": [volume], "nextCursor": "opaque+/="},
        "summary": {
            "activeRequested": {"quantity": "1536Mi", "bytes": 1610612736},
            "quotaUsed": {"quantity": "2Gi", "bytes": 2147483648},
            "activeVolumeCount": 2,
            "terminatingVolumeCount": 1,
            "minimumVolumeSize": "1Gi",
            "maximumVolumeSize": "10Gi",
            "customerMaximumTotalSize": "20Gi",
            "namespaceMaximumSize": "30Gi",
        },
        "delete": {"name": "datasets", "phase": "Deleting"},
    }


@pytest.fixture
def storage_client(storage_results):
    class Client:
        def __init__(self):
            self.calls = []

        async def create_storage_volume(self, name, size):
            self.calls.append(("create", (name, size), {}))
            return storage_results["create"]

        async def get_storage_volume(self, name):
            self.calls.append(("get", (name,), {}))
            return storage_results["get"]

        async def list_storage_volumes(self, *, limit, cursor):
            self.calls.append(("list", (), {"limit": limit, "cursor": cursor}))
            return storage_results["list"]

        async def get_storage_summary(self):
            self.calls.append(("summary", (), {}))
            return storage_results["summary"]

        async def delete_storage_volume(self, name):
            self.calls.append(("delete", (name,), {}))
            return storage_results["delete"]

    return Client()


@pytest.mark.parametrize("alias", ["storage", "s"])
@pytest.mark.parametrize(("words", "action", "positional", "keywords"), STORAGE_CASES)
def test_storage_lifecycle_grammar(alias, words, action, positional, keywords):
    args = command_line._command_parser().parse_args([alias, *words, "--json"])
    assert (args.command, args.storage_command, args.json) == ("storage", action, True)
    if positional:
        assert args.name == positional[0]
    if action == "create":
        assert args.size == positional[1]
    if action == "list":
        assert (args.limit, args.cursor) == (keywords["limit"], keywords["cursor"])
    if action == "delete":
        assert args.yes is False
        assert command_line._command_parser().parse_args([alias, *words, "--yes"]).yes


@pytest.mark.parametrize("limit", ["1", "10"])
def test_storage_list_limit_boundaries(limit):
    assert command_line._command_parser().parse_args(
        ["storage", "list", "--limit", limit]
    ).limit == int(limit)


@pytest.mark.parametrize(
    "words",
    [["list", "--limit", value] for value in ("0", "-1", "11", "1.5", "invalid")]
    + [[action] for action in ("wait", "resize", "update", "snapshot", "restore")]
    + [["create", "datasets"], ["get"], ["delete"], ["summary", "--yes"]],
)
def test_storage_rejects_invalid_or_excluded_commands(words):
    with pytest.raises(SystemExit) as error:
        command_line._command_parser().parse_args(["storage", *words])
    assert error.value.code == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(("words", "action", "positional", "keywords"), STORAGE_CASES)
async def test_storage_dispatch_is_thin_and_does_not_confirm(
    monkeypatch, storage_client, storage_results, words, action, positional, keywords
):
    monkeypatch.setattr(
        command_line,
        "_confirm_delete",
        lambda _: pytest.fail("dispatch must not confirm"),
    )
    args = command_line._command_parser().parse_args(["storage", *words])
    assert await command_line._execute(storage_client, args) is storage_results[action]
    assert storage_client.calls == [(action, positional, keywords)]


@pytest.mark.parametrize("action", ["create", "get", "list", "summary", "delete"])
@pytest.mark.parametrize("as_json", [False, True])
def test_storage_rendering(monkeypatch, storage_results, action, as_json):
    output = io.StringIO()
    monkeypatch.setattr(command_line, "console", Console(file=output, width=160))
    result = storage_results[action]
    command_line._render(result, as_json=as_json, storage_action=action)
    text = output.getvalue()
    if as_json:
        assert json.loads(text) == result
    elif action == "summary":
        for value in (
            "Active requested",
            "Quota used",
            "1610612736",
            "2147483648",
            "Active volumes",
            "Terminating volumes",
            "Minimum volume size",
            "Maximum volume size",
            "Customer aggregate allowance",
            "Namespace maximum",
            "1536Mi",
            "2Gi",
            "1Gi",
            "10Gi",
            "20Gi",
            "30Gi",
        ):
            assert value in text
        assert "2" in text and "1" in text
    elif action == "delete":
        assert "Deletion accepted" in text
        assert "datasets" in text and "Deleting" in text
        assert "Cleanup is asynchronous" in text
    elif action == "list":
        for value in ("datasets", "Pending", "1536Mi", "customer", "no", "opaque+/="):
            assert value in text
        assert "Access" not in text
    else:
        for value in (
            "datasets",
            "Pending",
            "1536Mi",
            "customer",
            "False",
            "2026-10-01T00:00:00Z",
            "Capacity",
            "Storage class",
            "Directory",
            "Access phase",
        ):
            assert value in text
        assert text.count("-") >= 4


@pytest.mark.parametrize("allowance", ["missing", None, "20Gi"])
@pytest.mark.parametrize("namespace_limit", ["missing", None, "30Gi"])
@pytest.mark.parametrize("as_json", [False, True])
def test_storage_summary_unavailable_policy(
    monkeypatch, storage_results, allowance, namespace_limit, as_json
):
    result = storage_results["summary"]
    for key, value in (
        ("customerMaximumTotalSize", allowance),
        ("namespaceMaximumSize", namespace_limit),
    ):
        if value == "missing":
            result.pop(key)
        else:
            result[key] = value
    before = json.loads(json.dumps(result))
    output = io.StringIO()
    monkeypatch.setattr(command_line, "console", Console(file=output, width=160))

    command_line._render(result, as_json=as_json, storage_action="summary")

    assert result == before
    if as_json:
        assert json.loads(output.getvalue()) == before
    else:
        text = output.getvalue()
        assert text.count("Unavailable") == sum(
            value in ("missing", None) for value in (allowance, namespace_limit)
        )
        assert "Active requested" in text and "1536Mi" in text
        for value in (allowance, namespace_limit):
            if value not in ("missing", None):
                assert value in text


@pytest.mark.asyncio
async def test_interactive_storage_summary_without_policy_keeps_shell_open(
    monkeypatch, capsys, storage_client, storage_results
):
    storage_results["summary"].pop("customerMaximumTotalSize")
    storage_results["summary"].pop("namespaceMaximumSize")
    output = _interactive_shell(
        monkeypatch, (lambda: "s summary", lambda: "s get datasets", lambda: "quit")
    )

    await command_line._prompt(storage_client)

    assert storage_client.calls == [("summary", (), {}), ("get", ("datasets",), {})]
    assert "Unavailable" in output.getvalue()
    assert "Storage Volume" in output.getvalue()
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("cursor", [None, "opaque+/="])
@pytest.mark.parametrize("as_json", [False, True])
def test_empty_storage_page_preserves_cursor(monkeypatch, cursor, as_json):
    output = io.StringIO()
    monkeypatch.setattr(command_line, "console", Console(file=output))
    result = {"items": [], "nextCursor": cursor}
    command_line._render(result, as_json=as_json, storage_action="list")
    if as_json:
        assert json.loads(output.getvalue()) == result
    else:
        assert "No tenant Storage Volumes found." in output.getvalue()
        assert ("Next cursor:" in output.getvalue()) == (cursor is not None)
        if cursor:
            assert cursor in output.getvalue()


@pytest.mark.parametrize("as_json", [False, True])
def test_storage_detail_populated_fields_and_all_lifecycle_phases(
    monkeypatch, storage_results, as_json
):
    output = io.StringIO()
    monkeypatch.setattr(command_line, "console", Console(file=output, width=160))
    volume = {
        **storage_results["get"],
        "capacity": "2Gi",
        "storageClass": "fast",
        "directoryName": "datasets-dir",
        "accessPhase": "Ready",
    }
    command_line._render(volume, as_json=as_json, storage_action="get")
    if as_json:
        assert json.loads(output.getvalue()) == volume
    else:
        for value in ("2Gi", "fast", "datasets-dir", "Ready"):
            assert value in output.getvalue()
    output.seek(0)
    output.truncate()
    result = {
        "items": [
            {**volume, "name": "default", "phase": "Bound", "ownership": "default"},
            {**volume, "name": "pending-volume", "phase": "Pending"},
            {**volume, "name": "lost-volume", "phase": "Lost", "ownership": "external"},
            {
                **volume,
                "name": "deleting-volume",
                "phase": "Bound",
                "deleting": True,
            },
        ],
        "nextCursor": None,
    }
    command_line._render(result, as_json=as_json, storage_action="list")
    if as_json:
        assert json.loads(output.getvalue()) == result
    else:
        for value in (
            "default",
            "external",
            "Bound",
            "Pending",
            "Lost",
            "yes",
            "no",
        ):
            assert value in output.getvalue()
        assert "Access" not in output.getvalue()
        assert "Ready" not in output.getvalue()
        assert "Next cursor:" not in output.getvalue()


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["create", "update", "ad-hoc"])
@pytest.mark.parametrize("selection", ["configured", "empty", "omitted"])
async def test_workload_yaml_mounts_pass_through(
    monkeypatch, tmp_path, action, selection
):
    path = tmp_path / "workload.yaml"
    path.write_text(
        "metadata: ignored\nspec:\n  components:\n    - name: worker\n"
        "      image: example:latest\n      mounts:\n"
        "        - volume: datasets\n          path: /input\n"
        "          futureOption: keep\n  futureSpecField: true\n"
    )
    spec = {
        "components": [
            {
                "name": "worker",
                "image": "example:latest",
                "mounts": [
                    {
                        "volume": "datasets",
                        "path": "/input",
                        "futureOption": "keep",
                    }
                ],
            }
        ],
        "futureSpecField": True,
    }
    if selection != "configured":
        if selection == "empty":
            spec["components"][0]["mounts"] = []
        else:
            del spec["components"][0]["mounts"]
        path.write_text(json.dumps({"spec": spec}))
    calls = []

    class Client:
        async def create_definition(self, name, *, spec, idempotency_key):
            calls.append((name, spec, idempotency_key))
            return {"definition": {"name": name}, "run": {"runId": "r-1"}}

        async def update_definition(self, name, *, spec):
            calls.append((name, spec, None))
            return {"name": name, "spec": spec}

        async def start_ad_hoc_run(self, *, spec, idempotency_key):
            calls.append((None, spec, idempotency_key))
            return {"runId": "r-1"}

    words = (
        ["run", "create", str(path)]
        if action == "ad-hoc"
        else ["workload", action, "example", str(path)]
    )
    if action != "update":
        words += ["--idempotency-key", "retry-key"]
    result = await command_line._execute(
        Client(), command_line._command_parser().parse_args(words)
    )
    assert calls == [
        (
            None if action == "ad-hoc" else "example",
            spec,
            None if action == "update" else "retry-key",
        )
    ]
    if action != "update":
        assert result["idempotencyKey"] == "retry-key"


@pytest.mark.asyncio
@pytest.mark.parametrize("alias", ["workload", "wl"])
@pytest.mark.parametrize("as_json", [False, True])
async def test_workload_get_renders_implicit_and_explicit_mounts(
    monkeypatch, alias, as_json
):
    output = io.StringIO()
    monkeypatch.setattr(command_line, "console", Console(file=output, width=160))
    result = {
        "name": "example",
        "revision": 7,
        "spec": {
            "components": [
                {
                    "name": "worker",
                    "mounts": [
                        {"volume": "datasets", "path": "/datasets"},
                        {"volume": "outputs", "path": "/outputs"},
                    ],
                },
                {"name": "helper", "mounts": None},
                {"name": "sidecar"},
                {"name": "empty", "mounts": []},
            ]
        },
    }

    class Client:
        async def get_definition(self, name):
            assert name == "example"
            return result

    args = command_line._command_parser().parse_args([alias, "get", "example"])
    response = await command_line._execute(Client(), args)
    assert response is result
    command_line._render(response, as_json=as_json)
    if as_json:
        assert json.loads(output.getvalue()) == result
    else:
        text = output.getvalue()
        assert "Workload Mounts (read-write)" in text
        assert text.count("default (implicit)") == 2
        assert text.count("/data ") == 2
        assert "datasets" in text and "/datasets" in text
        assert "outputs" in text and "/outputs" in text
        for name in ("worker", "helper", "sidecar", "empty"):
            assert name in text


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["no", "", "sure", "EOF", "nonTTY"])
async def test_delete_refusal_precedes_dns_auth_and_dispatch(monkeypatch, answer):
    monkeypatch.setattr(
        command_line.sys, "stdin", SimpleNamespace(isatty=lambda: answer != "nonTTY")
    )
    reads = []

    def read(prompt=""):
        reads.append(prompt)
        if answer == "EOF":
            raise EOFError
        return answer

    monkeypatch.setattr("builtins.input", read)
    for name in (
        "_check_controller_dns",
        "_check_keycloak_dns",
        "_session",
        "_execute",
    ):
        monkeypatch.setattr(
            command_line,
            name,
            lambda *a, **k: pytest.fail("refusal must precede DNS/auth/dispatch"),
        )
    args = command_line._parser().parse_args(["storage", "delete", "datasets"])
    with pytest.raises(
        RuntimeError,
        match="requires --yes" if answer == "nonTTY" else "Deletion cancelled",
    ):
        await command_line._run(args)
    assert reads == ([] if answer == "nonTTY" else [""])


@pytest.mark.asyncio
async def test_workload_delete_confirms_before_dispatch(monkeypatch, capsys):
    monkeypatch.setattr(command_line.sys, "stdin", SimpleNamespace(isatty=lambda: False))
    args = command_line._parser().parse_args(["workload", "delete", "example"])
    with pytest.raises(RuntimeError, match="requires --yes"):
        await command_line._run(args)

    monkeypatch.setattr(command_line.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", lambda prompt="": "yes")
    command_line._confirm_delete(args)
    assert "Existing Runs are kept" in capsys.readouterr().err

    delete = AsyncMock(return_value={"name": "example", "status": "Deleted"})
    result = await command_line._execute(SimpleNamespace(delete_definition=delete), args)
    delete.assert_awaited_once_with("example")
    assert result == {"name": "example", "status": "Deleted"}


@pytest.mark.parametrize("answer", ["y", "yes", " YES ", "Y"])
def test_terminal_delete_confirmation_uses_stderr(monkeypatch, capsys, answer):
    monkeypatch.setattr(command_line.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", lambda prompt="": answer)
    command_line._confirm_delete(
        command_line._command_parser().parse_args(
            ["storage", "delete", "datasets", "--json"]
        )
    )
    captured = capsys.readouterr()
    assert captured.out == ""
    for warning in (
        "datasets",
        "No backup or recovery",
        "uplinks, downlinks, archives, or listings",
        "[y/N]",
    ):
        assert warning in captured.err


@pytest.mark.parametrize(
    "words",
    [
        ["storage", "delete", "datasets", "--yes"],
        ["workload", "delete", "example", "--yes"],
        ["storage", "create", "datasets", "1Gi"],
        ["storage", "get", "datasets"],
        ["storage", "list"],
        ["storage", "summary"],
        ["workload", "get", "example"],
    ],
)
def test_confirmation_bypass_does_not_inspect_or_read_stdin(monkeypatch, capsys, words):
    monkeypatch.setattr(
        command_line.sys,
        "stdin",
        SimpleNamespace(isatty=lambda: pytest.fail("bypass must not inspect stdin")),
    )
    monkeypatch.setattr(
        "builtins.input", lambda prompt="": pytest.fail("bypass must not read stdin")
    )
    command_line._confirm_delete(
        command_line._command_parser().parse_args(words)
    )
    captured = capsys.readouterr()
    assert captured.out == captured.err == ""


def public_args(words):
    return command_line._parser().parse_args(
        words,
        namespace=argparse.Namespace(
            username=None,
            tenant=None,
            gsm_url=command_line.GROUND,
            mode="real",
            request_timeout=120.0,
        ),
    )


@pytest.fixture
def offline_session(monkeypatch, storage_client):
    events = []
    monkeypatch.setattr(
        command_line, "_check_controller_dns", lambda _: events.append("controller DNS")
    )
    monkeypatch.setattr(
        command_line, "_check_keycloak_dns", lambda _: events.append("auth DNS")
    )

    @asynccontextmanager
    async def session(username, tenant, *, tls_context, gsm_url, **_):
        assert (username, tenant) == (None, None)
        assert gsm_url == command_line.GROUND
        assert tls_context is not None
        events.append("session")
        yield storage_client, object()

    monkeypatch.setattr(command_line, "_session", session)
    return events


@pytest.mark.asyncio
@pytest.mark.parametrize(("words", "action", "positional", "keywords"), STORAGE_CASES)
@pytest.mark.parametrize("as_json", [False, True])
async def test_one_shot_storage_commands_offline(
    monkeypatch,
    capsys,
    offline_session,
    storage_client,
    storage_results,
    words,
    action,
    positional,
    keywords,
    as_json,
):
    output = io.StringIO()
    monkeypatch.setattr(command_line, "console", Console(file=output, width=160))
    monkeypatch.setattr(
        command_line.sys, "stdin", SimpleNamespace(isatty=lambda: False)
    )
    monkeypatch.setattr(
        "builtins.input", lambda prompt="": pytest.fail("--yes must not read stdin")
    )
    words = [*words, "--yes"] if action == "delete" else words
    args = public_args([*(["--json"] if as_json else []), "storage", *words])
    assert await command_line._run(args) == 0
    assert offline_session == ["session"]
    assert storage_client.calls == [(action, positional, keywords)]
    if as_json:
        assert json.loads(output.getvalue()) == storage_results[action]
    else:
        assert output.getvalue().strip()
        assert (
            "Tenant Storage Summary" if action == "summary" else "datasets"
        ) in output.getvalue()
    assert "REAL" in capsys.readouterr().err


@pytest.mark.asyncio
@pytest.mark.parametrize("as_json", [False, True])
async def test_one_shot_summary_without_policy(
    monkeypatch, capsys, offline_session, storage_client, storage_results, as_json
):
    result = storage_results["summary"]
    result.pop("customerMaximumTotalSize")
    result["namespaceMaximumSize"] = None
    output = io.StringIO()
    monkeypatch.setattr(command_line, "console", Console(file=output, width=160))
    args = public_args(["storage", "summary", *(["--json"] if as_json else [])])

    assert await command_line._run(args) == 0

    assert offline_session == ["session"]
    assert storage_client.calls == [("summary", (), {})]
    if as_json:
        assert json.loads(output.getvalue()) == result
    else:
        assert output.getvalue().count("Unavailable") == 2
    assert "REAL" in capsys.readouterr().err


@pytest.mark.asyncio
async def test_confirmed_one_shot_delete_keeps_json_clean(
    monkeypatch, capsys, offline_session, storage_client, storage_results
):
    output = io.StringIO()
    monkeypatch.setattr(command_line, "console", Console(file=output))
    monkeypatch.setattr(command_line.sys, "stdin", SimpleNamespace(isatty=lambda: True))

    def read(prompt=""):
        assert offline_session == []
        assert storage_client.calls == []
        return "yes"

    monkeypatch.setattr("builtins.input", read)
    args = public_args(["storage", "delete", "datasets", "--json"])
    assert await command_line._run(args) == 0
    assert json.loads(output.getvalue()) == storage_results["delete"]
    assert "Confirm deletion" in capsys.readouterr().err
    assert storage_client.calls == [("delete", ("datasets",), {})]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "answer", ["yes", "no", "", "EOF", "nonTTY", "bypass", "interrupt"]
)
@pytest.mark.parametrize("as_json", [False, True])
async def test_interactive_delete_safety(
    monkeypatch, capsys, storage_client, storage_results, answer, as_json
):
    line = "storage delete datasets"
    if answer == "bypass":
        line += " --yes"
    if as_json:
        line += " --json"
    output = _interactive_shell(monkeypatch, ())
    commands = iter((line, "quit"))
    reads = []
    tasks = []
    create_task = asyncio.create_task

    def start_task(coroutine):
        assert answer in {"yes", "bypass"}
        assert reads == ([""] if answer == "yes" else [])
        tasks.append(coroutine)
        return create_task(coroutine)

    monkeypatch.setattr(command_line.asyncio, "create_task", start_task)

    def read(prompt=""):
        if prompt:
            return next(commands)
        reads.append(prompt)
        assert storage_client.calls == []
        if answer == "EOF":
            raise EOFError
        if answer == "interrupt":
            raise KeyboardInterrupt
        if answer in {"nonTTY", "bypass"}:
            pytest.fail("nonTTY/--yes must not read confirmation")
        return answer

    monkeypatch.setattr("builtins.input", read)
    monkeypatch.setattr(
        command_line.sys,
        "stdin",
        SimpleNamespace(isatty=lambda: answer not in {"nonTTY", "bypass"}),
    )
    await command_line._prompt(storage_client)
    accepted = answer in {"yes", "bypass"}
    assert storage_client.calls == ([("delete", ("datasets",), {})] if accepted else [])
    assert len(tasks) == int(accepted)
    assert reads == ([] if answer in {"nonTTY", "bypass"} else [""])
    text = output.getvalue()
    if accepted and as_json:
        assert json.loads(text.split("\n", 1)[1]) == storage_results["delete"]
    elif accepted:
        assert "Deletion accepted" in text
    stderr = capsys.readouterr().err
    if not accepted and answer != "interrupt":
        diagnostic = "requires --yes" if answer == "nonTTY" else "Deletion cancelled"
        assert diagnostic in stderr
        assert diagnostic not in text
        assert "Deletion accepted" not in text
    assert ("Confirm deletion" in stderr) == (answer not in {"nonTTY", "bypass"})
    if answer == "interrupt":
        assert "Interrupted. Deletion was not submitted." in stderr


@pytest.mark.asyncio
@pytest.mark.parametrize("as_json", [False, True])
async def test_one_shot_workload_get_offline(
    monkeypatch, offline_session, storage_client, as_json
):
    output = io.StringIO()
    monkeypatch.setattr(command_line, "console", Console(file=output, width=160))
    result = {
        "name": "example",
        "revision": 1,
        "spec": {
            "components": [
                {
                    "name": "worker",
                    "mounts": [{"volume": "datasets", "path": "/datasets"}],
                },
            ]
        },
    }
    calls = []

    async def get_definition(name):
        calls.append(name)
        return result

    monkeypatch.setattr(storage_client, "get_definition", get_definition, raising=False)
    args = public_args(
        [
            "workload",
            "get",
            "example",
            *(["--json"] if as_json else []),
        ]
    )
    assert await command_line._run(args) == 0
    assert calls == ["example"]
    assert offline_session == ["session"]
    if as_json:
        assert json.loads(output.getvalue()) == result
    else:
        for value in (
            "example",
            "worker",
            "datasets",
            "/datasets",
        ):
            assert value in output.getvalue()


@pytest.mark.parametrize("failure", ["cancel", "nonTTY", "http", "interrupt"])
def test_main_delete_exit_codes(
    monkeypatch, capsys, offline_session, storage_client, failure
):
    monkeypatch.setattr(
        command_line.sys, "stdin", SimpleNamespace(isatty=lambda: failure != "nonTTY")
    )

    def read(prompt=""):
        if failure == "interrupt":
            raise KeyboardInterrupt
        return "no"

    monkeypatch.setattr("builtins.input", read)
    words = [
        "omnicloud-cli",
        "storage",
        "delete",
        "datasets",
    ]
    if failure == "http":
        words += ["--yes"]

        async def delete(name):
            request = httpx.Request(
                "DELETE", "https://controller.example/api/v1/storage/volumes/datasets"
            )
            response = httpx.Response(
                409, request=request, json={"detail": "Volume is protected"}
            )
            raise httpx.HTTPStatusError("conflict", request=request, response=response)

        monkeypatch.setattr(storage_client, "delete_storage_volume", delete)
    monkeypatch.setattr(command_line.sys, "argv", words)
    with pytest.raises(SystemExit) as error:
        command_line.main()
    assert error.value.code == (130 if failure == "interrupt" else 1)
    text = capsys.readouterr().err
    assert "Traceback" not in text
    if failure == "http":
        assert "Volume is protected" in text and "409" in text
        assert offline_session == ["session"]
    else:
        assert offline_session == []
        assert storage_client.calls == []
        if failure != "interrupt":
            assert (
                "requires --yes" if failure == "nonTTY" else "Deletion cancelled"
            ) in text


def test_real_sigint_during_delete_confirmation_keeps_shell_open(
    monkeypatch, capsys, storage_client
):
    output = _interactive_shell(monkeypatch, ())
    commands = iter(("storage delete datasets", "storage get datasets", "quit"))
    monkeypatch.setattr(command_line.sys, "stdin", SimpleNamespace(isatty=lambda: True))

    def read(prompt=""):
        if prompt:
            return next(commands)
        os.kill(os.getpid(), signal.SIGINT)
        raise AssertionError("SIGINT did not interrupt confirmation")

    monkeypatch.setattr("builtins.input", read)
    previous = signal.getsignal(signal.SIGINT)
    asyncio.run(command_line._prompt(storage_client))

    assert storage_client.calls == [("get", ("datasets",), {})]
    assert "Storage Volume" in output.getvalue()
    assert "Deletion accepted" not in output.getvalue()
    assert "Deletion was not submitted" in capsys.readouterr().err
    assert signal.getsignal(signal.SIGINT) is previous


@pytest.mark.asyncio
async def test_interactive_json_delete_http_failure_uses_stderr(
    monkeypatch, capsys, storage_client
):
    output = _interactive_shell(
        monkeypatch,
        (lambda: "storage delete datasets --yes --json", lambda: "quit"),
    )

    async def delete(name):
        request = httpx.Request(
            "DELETE", f"https://controller.example/storage/volumes/{name}"
        )
        response = httpx.Response(
            409, request=request, json={"detail": "Volume is in use"}
        )
        response.raise_for_status()

    monkeypatch.setattr(storage_client, "delete_storage_volume", delete)
    await command_line._prompt(storage_client)

    assert "Volume is in use" not in output.getvalue()
    assert "Volume is in use" in capsys.readouterr().err


@pytest.mark.parametrize("verbose", [False, True])
def test_billing_plan_displays_effective_capacity_without_mutating_response(verbose):
    result = {
        "effectiveCapacity": {"cpu": "16", "memory": "16", "gpu": 16},
        "meterTerms": [
            {"meter": "cpu", "capacityLimit": "4"},
            {"meter": "memory", "capacityLimit": "16"},
            {"meter": "gpu", "concurrentAccessLimit": 4},
        ],
    }
    display = command_line._billing_plan_display(result, verbose=verbose)
    assert display["meterTerms"] == [
        {"meter": "cpu", "capacityLimit": "16"},
        {"meter": "memory", "capacityLimit": "16"},
        {"meter": "gpu", "concurrentAccessLimit": 16},
    ]
    assert ("enrolledMeterTerms" in display) is verbose
    if verbose:
        assert display["enrolledMeterTerms"] == result["meterTerms"]
    assert result["meterTerms"][0]["capacityLimit"] == "4"
    assert result["meterTerms"][2]["concurrentAccessLimit"] == 4


@pytest.mark.parametrize("verbose", [False, True])
def test_plan_table_uses_one_concurrent_limit_column(monkeypatch, verbose):
    output = io.StringIO()
    monkeypatch.setattr(command_line, "console", Console(file=output, width=240))
    args = command_line._command_parser().parse_args(
        ["bl", "plan", *(["--verbose"] if verbose else [])]
    )
    result = {
        "effectiveCapacity": {"cpu": "16", "memory": "16", "gpu": 16},
        "meterTerms": [
            {"meter": "cpu", "capacityLimit": "4"},
            {"meter": "memory", "capacityLimit": "16"},
            {"meter": "gpu", "concurrentAccessLimit": 4},
            {"meter": "storage", "capacityLimit": None},
        ],
    }
    command_line._render_billing(result, args, as_json=False)
    rendered = output.getvalue()
    assert "Concurrent Limit" in rendered
    assert "Capacity Limit" not in rendered
    assert "Concurrent Access Limit" not in rendered
    assert "16 cores" in rendered
    assert "16 GiB" in rendered
    assert "16 GPU accesses" in rendered
    if verbose:
        assert "4 GPU accesses" in rendered
    assert result["meterTerms"][2]["concurrentAccessLimit"] == 4


@pytest.mark.parametrize(
    ("short", "long"),
    [
        (["s", "l"], ["storage", "list"]),
        (["s", "f", "pvc-a"], ["storage", "files", "pvc-a"]),
        (
            ["s", "u", "pvc-a", "local.txt", "remote.txt"],
            ["storage", "uplink", "pvc-a", "local.txt", "remote.txt"],
        ),
        (
            ["s", "d", "pvc-a", "remote.txt", "local.txt"],
            ["storage", "downlink", "pvc-a", "remote.txt", "local.txt"],
        ),
        (["w", "l"], ["workload", "list"]),
        (["wl", "g", "cuda"], ["workload", "get", "cuda"]),
        (
            ["w", "c", "cuda", "workload.yaml"],
            ["workload", "create", "cuda", "workload.yaml"],
        ),
        (
            ["wl", "u", "cuda", "workload.yaml"],
            ["workload", "update", "cuda", "workload.yaml"],
        ),
        (["w", "s", "cuda"], ["workload", "start", "cuda"]),
        (["r", "l"], ["run", "list"]),
        (["r", "h"], ["run", "history"]),
        (["r", "c", "workload.yaml"], ["run", "create", "workload.yaml"]),
        (["r", "g", "run-1"], ["run", "get", "run-1"]),
        (["r", "lo", "run-1"], ["run", "logs", "run-1"]),
        (
            ["r", "e", "run-1", "echo", "hello"],
            ["run", "exec", "run-1", "echo", "hello"],
        ),
        (["r", "ca", "run-1"], ["run", "cancel", "run-1"]),
        (["r", "w", "run-1"], ["run", "wait", "run-1"]),
        (["b", "c", "build.yaml"], ["build", "create", "build.yaml"]),
        (["b", "l"], ["build", "list"]),
        (["b", "h"], ["build", "history"]),
        (["b", "g", "build-1"], ["build", "get", "build-1"]),
        (["b", "lo", "build-1"], ["build", "logs", "build-1"]),
        (["b", "ca", "build-1"], ["build", "cancel", "build-1"]),
        (["b", "w", "build-1"], ["build", "wait", "build-1"]),
        (["i", "l"], ["image", "list"]),
        (["bl", "c", "g"], ["billing", "control", "get"]),
        (["bl", "p"], ["billing", "plan"]),
        (["bl", "u", "--storage"], ["billing", "usage", "--storage"]),
        (["bl", "s", "l"], ["billing", "statement", "list"]),
        (
            ["bl", "s", "g", "statement-1"],
            ["billing", "statement", "get", "statement-1"],
        ),
        (["bl", "s", "c"], ["billing", "statement", "current"]),
    ],
)
def test_customer_resource_and_action_shorthands_match_full_commands(short, long):
    parser = command_line._command_parser()
    assert vars(parser.parse_args(short)) == vars(parser.parse_args(long))


def test_customer_alias_help_and_contextual_completion():
    assert command_line._interactive_help_arguments(["w", "g"]) == ["w", "g", "--help"]
    assert command_line._interactive_help_arguments(["bl", "s"]) == [
        "bl",
        "s",
        "--help",
    ]
    assert command_line._interactive_help_arguments(["bl", "s", "g"]) == [
        "bl",
        "s",
        "g",
        "--help",
    ]
    assert command_line._interactive_help_arguments(["bl", "u", "help"]) == [
        "bl",
        "u",
        "--help",
    ]
    assert command_line._completion_candidates("r ", "lo", set()) == ["logs", "lo"]
    assert command_line._completion_candidates("r g run-", "run-", {"run-1"}) == [
        "run-1"
    ]
    assert command_line._completion_candidates(
        "b lo build-", "build-", set(), {"build-1"}
    ) == ["build-1"]
    assert "--storage" in command_line._completion_candidates("bl u --", "--", set())


def test_enrolled_unlimited_initial_overage_is_explicit(monkeypatch):
    output = io.StringIO()
    monkeypatch.setattr(command_line, "console", Console(file=output, width=220))
    args = command_line._command_parser().parse_args(["billing", "plan"])
    result = {
        "meterTerms": [
            {
                "meter": "cpu",
                "unit": "core_hour",
                "capacityLimit": "16",
                "overageEnabled": True,
                "overageLimitQuantity": None,
                "initialOverageLimitQuantity": None,
            }
        ]
    }
    command_line._render_billing(result, args, as_json=False)
    assert output.getvalue().count("Unlimited") == 2


def test_default_usage_shows_separate_storage_summary_and_keeps_volume_details_opt_in(
    monkeypatch,
):
    output = io.StringIO()
    monkeypatch.setattr(
        command_line, "console", Console(file=output, width=180, force_terminal=False)
    )
    result = {
        "meters": [],
        "storageUsage": {"unit": "gibibyte_hour", "observedQuantity": "120"},
        "storageReservations": [
            {
                "reservationId": "storage-volume",
                "volumeName": "default",
                "status": "active",
                "provisionedGib": "5",
                "elapsedHours": "24",
                "observedQuantity": "120",
            }
        ],
    }
    parser = command_line._command_parser()
    command_line._render_billing(
        result, parser.parse_args(["bl", "usage"]), as_json=False
    )
    rendered = output.getvalue()
    assert (
        "Provisioned Storage Usage" in rendered
        and "GiB-hours" in rendered
        and "120.00" in rendered
    )
    assert "Storage Reservations" not in rendered
    output.seek(0)
    output.truncate()
    command_line._render_billing(
        result, parser.parse_args(["bl", "usage", "--storage"]), as_json=False
    )
    rendered = output.getvalue()
    assert (
        "Storage Reservations" in rendered
        and "default" in rendered
        and "120.00" in rendered
    )
    assert (
        "Resource Overage" not in rendered
        and "Provisioned Storage Usage" not in rendered
    )


@pytest.mark.parametrize("flags", [[], ["--endpoint", command_line.GROUND]])
def test_default_ground_endpoint(monkeypatch, tmp_path, flags):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    seen = []

    async def run(args):
        seen.append(args)
        return 0

    monkeypatch.setattr(command_line, "_run", run)
    monkeypatch.setattr("sys.argv", ["omnicloud-cli", *flags])
    command_line.main()
    assert seen[0].gsm_url == command_line.GROUND
    assert seen[0].mode == "real"


def test_public_sign_in_rejects_another_endpoint(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(
        "sys.argv", ["omnicloud-cli", "--endpoint", "https://custom.example"]
    )
    with pytest.raises(SystemExit) as error:
        command_line.main()
    assert error.value.code == 1


def test_saved_login_starts_real_and_does_not_persist_runtime_mode(
    tmp_path, monkeypatch
):
    import json

    config = tmp_path / "client.local.json"
    profile = {
        "username": "saved-user",
        "tenant": "saved-tenant",
        "endpoint": command_line.GROUND,
        "mode": "real",
    }
    config.write_text(json.dumps(profile))
    seen = []

    async def run(options):
        seen.append((options.username, options.tenant, options.mode))
        options.mode = "dev"
        return 0

    monkeypatch.setattr(command_line, "_run", run)
    for _ in range(2):
        monkeypatch.setattr("sys.argv", ["omnicloud-cli", "--config", str(config)])
        command_line.main()
    assert seen == [(None, None, "real")] * 2
    assert json.loads(config.read_text()) == profile


@pytest.mark.parametrize("flag", ["--spacecraft", "--endpoint"])
def test_select_reviewed_devkit_01(monkeypatch, tmp_path, flag):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    host = "https://ground-devkit-01.public.dphispace.com"
    seen = []

    async def run(args):
        seen.append(args.gsm_url)
        return 0

    monkeypatch.setattr(command_line, "_run", run)
    target = "thor-devkit-01" if flag == "--spacecraft" else host
    monkeypatch.setattr("sys.argv", ["omnicloud-cli", flag, target])
    command_line.main()
    assert seen == [host]


def test_unknown_spacecraft_rejected(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr("sys.argv", ["omnicloud-cli", "--spacecraft", "unknown"])
    with pytest.raises(SystemExit) as error:
        command_line.main()
    assert error.value.code == 2


@pytest.mark.parametrize("command", ["ai", "a"])
def test_retired_inference_command_is_absent_from_cli(command):
    parser = command_line._command_parser()
    choices = command_line._subcommands(parser)
    assert choices is not None
    assert command not in choices.choices
    assert command not in command_line._completion_candidates("", "", set())
    assert command_line._interactive_help_arguments([command]) is None
    with pytest.raises(SystemExit):
        parser.parse_args([command, "models"])
