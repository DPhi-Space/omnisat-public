import asyncio
import io
import os
import signal
import time
from types import SimpleNamespace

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
    assert parser.prog == "cc-cli"
    assert parser.parse_args(["wl", "list"]).command == "list"
    assert parser.parse_args(["r", "create", "workload.yaml"]).command == "run"
    assert parser.parse_args(["b", "create", "build.yaml"]).command == "build"
    assert parser.parse_args(["s", "list"]).command == "storage"
    assert parser.parse_args(["i", "list"]).command == "images"
    assert parser.parse_args(["bl", "plan"]).command == "billing"
    assert parser.parse_args(["ai", "chat", "hello"]).ai_command == "chat"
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
    assert "usage: cc-cli" not in capsys.readouterr().out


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
    monkeypatch.setattr("sys.argv", ["cc-cli", "user", "tenant", "run", "wait", "r"])

    with pytest.raises(SystemExit) as exit_info:
        command_line.main()

    assert exit_info.value.code == 130


@pytest.mark.asyncio
@pytest.mark.parametrize("downlink_override", [None, "https://files.example/downlink"])
async def test_cli_session_uses_public_gateway_defaults(monkeypatch, downlink_override):
    clients: list[str | None] = []

    class HttpClient:
        def __init__(self, *, base_url=None, **_):
            clients.append(base_url)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

    class Authenticator:
        def __init__(self, *_args, token_url: str, **_kwargs):
            assert token_url == (
                "https://keycloak.dphi.space/realms/omnisat/protocol/openid-connect/token"
            )

        async def password_grant(self, **kwargs):
            assert kwargs["client_id"] == "customer-cli"
            return SimpleNamespace(access_token="token")

        async def refresh(self, **_):
            return SimpleNamespace(access_token="refreshed")

    monkeypatch.delenv("DOWNLINK_SERVICE_URL", raising=False)
    if downlink_override:
        monkeypatch.setenv("DOWNLINK_SERVICE_URL", downlink_override)
    monkeypatch.delenv("CUSTOMER_CONTROLLER_URL", raising=False)
    monkeypatch.delenv("KEYCLOAK_URL", raising=False)
    monkeypatch.setenv("KEYCLOAK_PASSWORD", "password")
    monkeypatch.setattr(command_line.httpx, "AsyncClient", HttpClient)
    monkeypatch.setattr(command_line, "KeycloakAuthenticator", Authenticator)

    async with command_line._session("alice", "tenant-a") as (client, billing):
        assert client._access_token == "token"
        assert client._downlink_base_url == (
            downlink_override or "https://api.dphi.space/downlink"
        )
        assert billing._access_token == "token"

    assert clients == [
        "https://api.dphi.space/customer-controller/",
        "https://api.dphi.space/billing-manager/",
        None,
    ]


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
async def test_execute_builds_customer_ai_requests():
    calls: list[dict] = []

    class Client:
        async def ai_chat(self, **kwargs: object) -> dict:
            calls.append(kwargs)
            return {"choices": []}

    args = command_line._command_parser().parse_args(
        ["ai", "chat", "hello", "--system", "be brief", "--max-tokens", "12"]
    )
    assert await command_line._execute(Client(), args) == {"choices": []}  # type: ignore[arg-type]
    assert calls == [
        {
            "model": "qwen2.5-0.5b-instruct",
            "messages": [
                {"role": "system", "content": "be brief"},
                {"role": "user", "content": "hello"},
            ],
            "temperature": 0.0,
            "max_tokens": 12,
        }
    ]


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
        (["a", "m"], ["ai", "models"]),
        (["a", "c", "hello"], ["ai", "chat", "hello"]),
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
