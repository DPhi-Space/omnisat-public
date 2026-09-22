import asyncio
from types import SimpleNamespace

import httpx
import pytest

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

    async with command_line._session("alice", "tenant-a") as client:
        assert client._access_token == "token"
        assert client._downlink_base_url == (
            downlink_override or "https://api.dphi.space/downlink"
        )

    assert clients == ["https://api.dphi.space/customer-controller/", None]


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
