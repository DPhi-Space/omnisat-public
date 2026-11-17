"""WSL handoff fixtures never register a real Windows protocol handler."""

import base64
import importlib.util
import io
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

SPEC = importlib.util.spec_from_file_location(
    "wsl_enrollment", Path(__file__).resolve().parents[2] / "scripts/wsl_enrollment.py"
)
B = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(B)
CALLBACK = (
    "com.cloudflare.warp://dphispace.cloudflareaccess.com/auth?token=fixture-secret"
)


def session(tmp_path):
    tmp_path.chmod(0o700)
    (tmp_path / "session.json").write_text(
        json.dumps({"deadline": B.time.time() + 100})
    )
    return tmp_path


@pytest.mark.parametrize("callback", [CALLBACK, CALLBACK + "&extra=value"])
def test_receiver_delivers_secret_only_to_warp(callback, tmp_path, monkeypatch, capsys):
    directory = session(tmp_path)
    monkeypatch.setattr(B.sys, "stdin", io.StringIO(callback + "\n"))
    run = Mock(return_value=SimpleNamespace(returncode=0, stdout="OMNICLOUD_BRIDGE_OK"))
    monkeypatch.setattr(B.subprocess, "run", run)
    assert B.receive(directory) == 0
    assert run.call_args.args[0] == [
        "warp-cli",
        "--accept-tos",
        "registration",
        "token",
        callback,
    ]
    assert run.call_args.kwargs["capture_output"]
    assert (directory / "result").read_text() == "accepted"
    assert all("fixture-secret" not in file.read_text() for file in directory.iterdir())
    assert "fixture-secret" not in str(capsys.readouterr())
    assert B.receive(directory) == 1
    assert run.call_count == 1


@pytest.mark.parametrize(
    "callback",
    [
        "",
        CALLBACK.replace("com.cloudflare.warp", "https"),
        CALLBACK.replace("dphispace.", "other."),
        CALLBACK + "#fragment",
        CALLBACK.replace("/auth?", "/other?"),
        CALLBACK.replace("token=fixture-secret", "token="),
        CALLBACK.replace("fixture-secret", 'bad"argument'),
        CALLBACK + "\x01",
        CALLBACK + " " * 32769,
    ],
    ids=[
        "empty",
        "scheme",
        "host",
        "fragment",
        "path",
        "token",
        "quote",
        "control",
        "oversized",
    ],
)
def test_receiver_rejects_bad_callbacks(callback, tmp_path, monkeypatch):
    monkeypatch.setattr(B.sys, "stdin", io.StringIO(callback))
    run = Mock()
    monkeypatch.setattr(B.subprocess, "run", run)
    assert B.receive(session(tmp_path)) == 1
    run.assert_not_called()


@pytest.mark.parametrize("state", ["missing", "expired", "public", "symlink"])
def test_receiver_requires_private_active_session(state, tmp_path, monkeypatch):
    directory = tmp_path / "session"
    directory.mkdir(mode=0o700)
    if state != "missing":
        (directory / "session.json").write_text(
            json.dumps({"deadline": 0 if state == "expired" else B.time.time() + 100})
        )
    if state == "public":
        directory.chmod(0o755)
    if state == "symlink":
        alias = tmp_path / "alias"
        alias.symlink_to(directory)
        directory = alias
    run = Mock()
    monkeypatch.setattr(B.subprocess, "run", run)
    assert B.receive(directory) == 1
    run.assert_not_called()


@pytest.mark.parametrize(
    "outcome",
    [
        SimpleNamespace(returncode=1),
        OSError(),
        B.subprocess.TimeoutExpired("warp-cli", 30),
    ],
)
def test_receiver_reports_sanitized_failure(outcome, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(B.sys, "stdin", io.StringIO(CALLBACK))
    monkeypatch.setattr(
        B.subprocess,
        "run",
        Mock(side_effect=outcome)
        if isinstance(outcome, Exception)
        else Mock(return_value=outcome),
    )
    assert B.receive(session(tmp_path)) == 1
    assert (tmp_path / "result").read_text() == "failed"
    assert "fixture-secret" not in str(capsys.readouterr())


def test_urls_preserve_enrollment_session_and_filter_callback():
    actual = "https://dphispace.cloudflareaccess.com/warp?session=active&state=one"
    assert B.enrollment_urls(
        "Open " + actual + "\n" + CALLBACK + "\nhttps://evil.example/warp\n" + actual
    ) == [actual]


def test_powershell_uses_stdin_for_administration(monkeypatch):
    monkeypatch.setattr(B.shutil, "which", lambda _: "/windows/powershell.exe")
    run = Mock(return_value=SimpleNamespace(returncode=0, stdout="OMNICLOUD_BRIDGE_OK"))
    monkeypatch.setattr(B.subprocess, "run", run)
    B.powershell("Start", {"arguments": 'distro with spaces and "quotes"'})
    assert run.call_args.args[0][-2:] == ["-Command", "-"]
    assert "distro with spaces" not in run.call_args.kwargs["input"]
    assert (
        base64.b64encode(
            json.dumps({"arguments": 'distro with spaces and "quotes"'}).encode()
        ).decode()
        in run.call_args.kwargs["input"]
    )


def test_powershell_missing_interop_is_actionable(monkeypatch):
    monkeypatch.setattr(B.shutil, "which", lambda _: None)
    with pytest.raises(B.BridgeError, match="interop"):
        B.powershell("Install")


@pytest.mark.parametrize(
    "outcome", ["success", "callback_failure", "timeout", "command_failure"]
)
@pytest.mark.parametrize("cleanup_fails", [False, True])
def test_enrollment_listener_lifecycle(outcome, cleanup_fails, monkeypatch, capsys):
    monkeypatch.setenv("WSL_DISTRO_NAME", 'Test Distribution "quoted"')
    monkeypatch.setattr(
        B.pwd, "getpwuid", lambda _: SimpleNamespace(pw_name="test-user")
    )
    monkeypatch.setattr(B.shutil, "which", lambda _: "wsl.exe")

    def windows_call(mode, config=None):
        if mode == "Finish" and cleanup_fails:
            raise B.BridgeError("cleanup-secret-detail")

    windows = Mock(side_effect=windows_call)
    show = Mock()
    monkeypatch.setattr(B, "powershell", windows)
    sessions = []

    def registration(directory, emit):
        sessions.append(directory)
        assert [call.args[0] for call in windows.call_args_list] == ["Install", "Start"]
        emit("https://dphispace.cloudflareaccess.com/warp?session=active")
        if outcome == "callback_failure":
            (directory / "result").write_text("failed")
        if outcome == "command_failure":
            raise B.BridgeError("command failed")

    monkeypatch.setattr(B, "start_registration", registration)
    registration_show = Mock(
        return_value={"account": {"organization": "dphispace"}}
        if outcome == "success"
        else None
    )
    times = iter([0, 181] if outcome == "timeout" else [0, 1])
    if outcome == "success":
        assert (
            B.enroll(registration_show, show, clock=lambda: next(times))
            == registration_show.return_value
        )
    else:
        expected = {
            "callback_failure": "rejected",
            "timeout": "did not reach",
            "command_failure": "command failed",
        }[outcome]
        with pytest.raises(B.BridgeError, match=expected):
            B.enroll(registration_show, show, clock=lambda: next(times))
    assert windows.call_args_list[-1].args[0] == "Finish"
    arguments = windows.call_args_list[1].args[1]["arguments"]
    assert '--distribution "Test Distribution \\"quoted\\""' in arguments
    assert "--user test-user --exec" in arguments
    assert "fixture-secret" not in arguments
    assert not sessions[0].exists()
    assert "cleanup-secret-detail" not in str(show.call_args_list)
    assert show.call_count == (2 if cleanup_fails else 1)
    assert "fixture-secret" not in str(capsys.readouterr())


def test_bridge_conflict_stops_before_registration(monkeypatch):
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu")
    monkeypatch.setattr(B.shutil, "which", lambda _: "wsl.exe")
    monkeypatch.setattr(
        B,
        "powershell",
        Mock(side_effect=B.BridgeError("Another application owns protocol")),
    )
    start = Mock()
    monkeypatch.setattr(B, "start_registration", start)
    with pytest.raises(B.BridgeError, match="owns protocol"):
        B.enroll(Mock(), Mock())
    start.assert_not_called()


def test_registration_prints_url_requested_by_real_process(tmp_path, monkeypatch):
    # Exercise actual pipe reading and browser interception with a fixture executable.
    warp = tmp_path / "warp-cli"
    warp.write_text(
        '#!/bin/sh\n"$BROWSER" "https://dphispace.cloudflareaccess.com/warp?session=fixture"\n'
    )
    warp.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path) + ":" + B.os.environ["PATH"])
    emit = Mock()
    B.start_registration(tmp_path, emit)
    emit.assert_called_once_with(
        "https://dphispace.cloudflareaccess.com/warp?session=fixture"
    )


def test_registration_never_fabricates_url(tmp_path, monkeypatch):
    warp = tmp_path / "warp-cli"
    warp.write_text('#!/bin/sh\nprintf "Success\\n"\n')
    warp.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path) + ":" + B.os.environ["PATH"])
    with pytest.raises(B.BridgeError, match="did not expose"):
        B.start_registration(tmp_path, Mock())


@pytest.mark.skipif(
    not B.shutil.which("powershell.exe"),
    reason="Requires Windows PowerShell through WSL interop",
)
def test_windows_handler_lifecycle_in_isolated_registry(tmp_path, monkeypatch):
    """Compile the real launcher and exercise PS against a unique test protocol.

    Never touches com.cloudflare.warp or its real Windows default-app selection.
    Run this test from WSL to validate the Windows half of the bridge.
    """
    identity = "OmniCloudBridgeTest" + B.uuid.uuid4().hex
    source = (
        B.SCRIPT.read_text()
        .replace(
            "Join-Path $env:LOCALAPPDATA 'OmniCloud\\WslEnrollment'",
            "Join-Path $env:TEMP '" + identity + "'",
        )
        .replace("com.cloudflare.warp", identity.lower())
    )
    fixture_script = tmp_path / "fixture.ps1"
    fixture_script.write_text(source)
    monkeypatch.setattr(B, "SCRIPT", fixture_script)
    config = {
        "script": base64.b64encode(source.encode()).decode(),
        "launcher": base64.b64encode(
            (
                Path(__file__).resolve().parents[2] / "scripts/wsl_bridge_launcher.cs"
            ).read_bytes()
        ).decode(),
    }
    # Each powershell call is a separate process, matching real setup operation.
    try:
        B.powershell("Install", config)
        B.powershell("Install", config)  # Idempotent update, including hash checks.
        B.powershell(
            "Start", {"id": "first", "arguments": "--distribution Test --exec false"}
        )
        with pytest.raises(B.BridgeError, match="active"):
            B.powershell("Start", {"id": "second", "arguments": "unused"})
        B.powershell("Finish", {"id": "wrong"})
        with pytest.raises(B.BridgeError, match="active"):
            B.powershell("Remove")
        B.powershell("Finish", {"id": "first"})
        # Foreign registry data must block removal.
        modified = tmp_path / "modified.ps1"
        modified.write_text(
            source.replace(
                "    With-Lock {",
                "    New-ItemProperty -LiteralPath $key -Name ForeignData -Value 'keep' -Force | Out-Null\n    With-Lock {",
            )
        )
        monkeypatch.setattr(B, "SCRIPT", modified)
        with pytest.raises(B.BridgeError, match="modified"):
            B.powershell("Remove")
        modified.write_text(
            source.replace(
                "    With-Lock {",
                "    Remove-ItemProperty -LiteralPath $key -Name ForeignData\n    With-Lock {",
            )
        )
        B.powershell("Remove")
        monkeypatch.setattr(B, "SCRIPT", fixture_script)
        B.powershell("Remove")  # Already removed is harmless.
    finally:
        # Only the unique test keys and directory are eligible for cleanup.
        cleanup = tmp_path / "cleanup.ps1"
        cleanup.write_text(
            source[: source.index("try {\n    With-Lock")]
            + "\nRemove-Item -Recurse -Force -LiteralPath $key -ErrorAction SilentlyContinue\nRemove-Item -Recurse -Force -LiteralPath $bridgeRoot -ErrorAction SilentlyContinue\n[Console]::Out.WriteLine('OMNICLOUD_BRIDGE_OK')\n"
        )
        monkeypatch.setattr(B, "SCRIPT", cleanup)
        B.powershell("Remove")


@pytest.mark.skipif(
    not B.shutil.which("powershell.exe"),
    reason="Requires Windows PowerShell through WSL interop",
)
def test_windows_callback_duplicate_and_notification_lock_order():
    root = Path(__file__).resolve().parents[2]
    source = (root / "scripts/wsl_bridge_launcher.cs").read_text()
    harness = (root / "tests/windows/wsl_bridge_regression.cs").read_text()
    # Compile as one library, with using directives before all type declarations.
    imports = []
    bodies = []
    for part in (source, harness):
        bodies.append(
            "\n".join(
                line for line in part.splitlines() if not line.startswith("using ")
            )
        )
        imports.extend(line for line in part.splitlines() if line.startswith("using "))
    encoded = base64.b64encode(
        ("\n".join(dict.fromkeys(imports)) + "\n" + "\n".join(bodies)).encode()
    ).decode()
    script = (
        "$ErrorActionPreference = 'Stop'\n"
        "$directory = Join-Path $env:TEMP ('OmniCloudCallbackTest-' + [Guid]::NewGuid().ToString('N'))\n"
        "try {\n"
        "  $null = New-Item -ItemType Directory -Path $directory\n"
        f"  $source = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{encoded}'))\n"
        "  Add-Type -TypeDefinition $source -Language CSharp -ReferencedAssemblies @('System.dll', 'System.Core.dll', 'System.Xml.dll', 'System.Runtime.Serialization.dll', 'System.Windows.Forms.dll')\n"
        "  [CallbackRegression]::Run($directory)\n"
        "  [Console]::Out.WriteLine('CALLBACK_REGRESSION_OK')\n"
        "} catch { [Console]::Error.WriteLine($_.Exception.ToString()); exit 1 }\n"
        "finally { if (Test-Path -LiteralPath $directory) { Remove-Item -Recurse -LiteralPath $directory } }\n\n"
    )
    result = B.subprocess.run(
        [
            B.shutil.which("powershell.exe"),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "-",
        ],
        input=script,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stderr
    assert "CALLBACK_REGRESSION_OK" in result.stdout, result.stderr
