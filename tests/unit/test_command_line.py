import asyncio
import io
import json
import os
import signal
import time
from contextlib import asynccontextmanager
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
    assert parser.parse_args(["ai", "chat", "hello"]).ai_command == "chat"
    with pytest.raises(SystemExit):
        parser.parse_args(["tenant", "list"])


def test_billing_command_grammar_help_and_completion():
    parser = command_line._command_parser()
    assert (
        parser.parse_args(["billing", "control", "get"]).billing_resource == "control"
    )
    assert parser.parse_args(["billing", "plan", "get"]).billing_action == "get"
    assert (
        parser.parse_args(["billing", "usage", "current"]).billing_action == "current"
    )
    listing = parser.parse_args(
        ["billing", "statement", "list", "--limit", "10", "--cursor", "next"]
    )
    assert (listing.limit, listing.cursor) == (10, "next")
    assert (
        parser.parse_args(["billing", "statement", "get", "s-1"]).statement_id == "s-1"
    )
    with pytest.raises(SystemExit):
        parser.parse_args(["billing", "plan", "get", "tenant-b"])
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
    assert command_line._interactive_help_arguments(["billing", "plan"]) == [
        "billing",
        "plan",
        "--help",
    ]
    assert command_line._interactive_help_arguments(["billing", "plan", "get"]) is None
    assert command_line._interactive_help_arguments(
        ["billing", "plan", "get", "help"]
    ) == ["billing", "plan", "get", "--help"]
    assert command_line._completion_candidates("billing ", "", set()) == [
        "control",
        "plan",
        "usage",
        "statement",
    ]
    assert command_line._completion_candidates("billing statement ", "", set()) == [
        "list",
        "get",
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

        async def list_statements(self, *, limit, cursor):
            return {"kind": "list", "limit": limit, "cursor": cursor}

        async def get_statement(self, statement_id):
            return {"kind": "detail", "id": statement_id}

    billing = Billing()
    parser = command_line._command_parser()
    cases = (
        (["billing", "control", "get"], {"kind": "control"}),
        (["billing", "plan", "get"], {"kind": "plan"}),
        (["billing", "usage", "current"], {"kind": "usage"}),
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


def test_billing_rich_and_json_output_preserve_decimal_strings(monkeypatch):
    output = io.StringIO()
    monkeypatch.setattr(
        command_line, "console", Console(file=output, force_terminal=False)
    )
    args = command_line._command_parser().parse_args(["billing", "usage", "current"])
    result = {"meters": [{"charge": "0.000000000000000001"}]}

    command_line._render_billing(result, args, as_json=False)
    assert "Billing Manager" in output.getvalue()
    assert "0.000000000000000001" in output.getvalue()
    output.seek(0)
    output.truncate()
    command_line._render_billing(result, args, as_json=True)
    assert '"0.000000000000000001"' in output.getvalue()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("billing control get", "control-data"),
        ("billing plan get", "plan-data"),
        ("billing usage current", "usage-data"),
        ("billing statement list", "statement-list-data"),
        ("billing statement get statement-1", "statement-data"),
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
        "_confirm_storage_delete",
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
async def test_workload_yaml_mounts_pass_through(monkeypatch, tmp_path, action):
    path = tmp_path / "workload.yaml"
    path.write_text(
        "metadata: ignored\nspec:\n  components:\n    - name: worker\n"
        "      image: example:latest\n      mounts:\n"
        "        - volume: datasets\n"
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
                        "futureOption": "keep",
                    }
                ],
            }
        ],
        "futureSpecField": True,
    }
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
                    "mounts": [{"volume": "datasets"}, {"volume": "outputs"}],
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
        assert text.count("default (implicit)") == 4
        assert text.count("/data ") == 4
        assert "datasets" in text and "/pvc/datasets" in text
        assert "outputs" in text and "/pvc/outputs" in text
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
    args = command_line._parser().parse_args(
        ["alice", "tenant-a", "storage", "delete", "datasets"]
    )
    with pytest.raises(
        RuntimeError,
        match="requires --yes" if answer == "nonTTY" else "Deletion cancelled",
    ):
        await command_line._run(args)
    assert reads == ([] if answer == "nonTTY" else [""])


@pytest.mark.parametrize("answer", ["y", "yes", " YES ", "Y"])
def test_terminal_delete_confirmation_uses_stderr(monkeypatch, capsys, answer):
    monkeypatch.setattr(command_line.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", lambda prompt="": answer)
    command_line._confirm_storage_delete(
        command_line._command_parser().parse_args(
            ["storage", "delete", "datasets", "--json"]
        )
    )
    captured = capsys.readouterr()
    assert captured.out == ""
    for warning in (
        "datasets",
        "No backup or recovery",
        "uploads, downloads, archives, or listings",
        "[y/N]",
    ):
        assert warning in captured.err


@pytest.mark.parametrize(
    "words",
    [
        ["storage", "delete", "datasets", "--yes"],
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
    command_line._confirm_storage_delete(
        command_line._command_parser().parse_args(words)
    )
    captured = capsys.readouterr()
    assert captured.out == captured.err == ""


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
    async def session(username, tenant, *, tls_context):
        assert (username, tenant) == ("alice", "tenant-a")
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
    args = command_line._parser().parse_args(
        ["alice", "tenant-a", *(["--json"] if as_json else []), "storage", *words]
    )
    assert await command_line._run(args) == 0
    assert offline_session == ["controller DNS", "auth DNS", "session"]
    assert storage_client.calls == [(action, positional, keywords)]
    if as_json:
        assert json.loads(output.getvalue()) == storage_results[action]
    else:
        assert output.getvalue().strip()
        assert (
            "Tenant Storage Summary" if action == "summary" else "datasets"
        ) in output.getvalue()
    assert capsys.readouterr().err == ""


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
    args = command_line._parser().parse_args(
        ["alice", "tenant-a", "storage", "delete", "datasets", "--json"]
    )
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
                    "mounts": [{"volume": "datasets"}],
                },
            ]
        },
    }
    calls = []

    async def get_definition(name):
        calls.append(name)
        return result

    monkeypatch.setattr(storage_client, "get_definition", get_definition, raising=False)
    args = command_line._parser().parse_args(
        [
            "alice",
            "tenant-a",
            "workload",
            "get",
            "example",
            *(["--json"] if as_json else []),
        ]
    )
    assert await command_line._run(args) == 0
    assert calls == ["example"]
    assert offline_session == ["controller DNS", "auth DNS", "session"]
    if as_json:
        assert json.loads(output.getvalue()) == result
    else:
        for value in (
            "example",
            "worker",
            "datasets",
            "/pvc/datasets",
            "default (implicit)",
            "/data",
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
    words = ["cc-cli", "alice", "tenant-a", "storage", "delete", "datasets"]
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
        assert offline_session == ["controller DNS", "auth DNS", "session"]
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
