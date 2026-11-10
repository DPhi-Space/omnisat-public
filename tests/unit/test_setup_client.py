"""Installer fixtures never invoke sudo, change WARP or access the network."""

import importlib.util
import os
import shlex
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

SPEC = importlib.util.spec_from_file_location(
    "setup_client", Path(__file__).resolve().parents[2] / "scripts/setup_client.py"
)
S = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(S)

ARCH_RELEASES = [
    ({"ID": "arch"}, True),
    ({"ID": "omarchy", "ID_LIKE": "arch"}, True),
    ({"ID": "derivative", "ID_LIKE": "other arch linux"}, True),
    ({"ID_LIKE": "\tarch\nother "}, True),
    ({}, False),
    ({"ID": "unknown", "ID_LIKE": ""}, False),
    ({"ID": "archlinux", "ID_LIKE": "archlinux march arch-like"}, False),
    ({"ID": "unknown", "ID_LIKE": "debian"}, False),
]


@pytest.mark.parametrize("release,accepted", ARCH_RELEASES)
def test_arch_family_platforms(release, accepted):
    assert S.is_arch(release) is accepted
    test_platforms("Linux", "x86_64", release, accepted)


@pytest.mark.parametrize("release,accepted", ARCH_RELEASES)
@pytest.mark.parametrize("python_available", [True, False])
def test_shell_arch_family_routing(tmp_path, release, accepted, python_available):
    # Run the bootstrap against fixture OS metadata and commands. Only the
    # interactive/user guards are bypassed; no host package manager can run.
    script = (S.ROOT / "scripts/setup-client.sh").read_text()
    metadata = tmp_path / "os-release"
    metadata.write_text("\n".join(f"{k}={shlex.quote(v)}" for k, v in release.items()))
    script = script.replace(". /etc/os-release", f". {shlex.quote(str(metadata))}")
    script = script.replace('[[ "$EUID" -eq 0 ]]', "false")
    script = script.replace("[[ ! -t 0 ]]", "false")
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    bootstrap = scripts / "setup-client.sh"
    bootstrap.write_text(script)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "dirname").symlink_to(shutil.which("dirname"))
    commands = {
        "uname": 'if [[ "$1" == -s ]]; then echo Linux; else echo x86_64; fi',
        "python3": (
            'if [[ "$1" == -c ]]; then exit 0; fi; echo helper-dispatched'
            if python_available
            else "exit 1"
        ),
        "sudo": 'echo "package-command: $*"; exit 1',
    }
    for name, body in commands.items():
        executable = bin_dir / name
        executable.write_text("#!/bin/bash\n" + body + "\n")
        executable.chmod(0o755)
    result = subprocess.run(
        ["/bin/bash", str(bootstrap)],
        input="y\n",
        text=True,
        capture_output=True,
        env={**os.environ, "PATH": str(bin_dir)},
        timeout=10,
    )
    output = result.stdout + result.stderr
    if not accepted:
        assert "Automatic setup supports" in output
        assert "helper-dispatched" not in output
        assert "package-command:" not in output
    elif python_available:
        assert result.returncode == 0
        assert "helper-dispatched" in output
    else:
        assert "package-command: pacman -Syu --needed python" in output
    assert "apt-get" not in output


@pytest.mark.parametrize(
    "name,arch,release,accepted",
    [
        ("Darwin", "arm64", {}, True),
        ("Darwin", "x86_64", {}, True),
        ("Linux", "x86_64", {"ID": "ubuntu"}, True),
        ("Linux", "aarch64", {"ID": "debian"}, True),
        ("Windows", "AMD64", {}, False),
        ("Linux", "x86_64", {"ID": "arch"}, True),
        ("Linux", "armv7l", {"ID": "ubuntu"}, False),
    ],
)
def test_platforms(name, arch, release, accepted):
    with (
        patch.object(S.platform, "system", return_value=name),
        patch.object(S.platform, "machine", return_value=arch),
        patch.object(S.platform, "freedesktop_os_release", return_value=release),
    ):
        if accepted:
            assert S.system() == (name, release)
        else:
            with pytest.raises(S.SetupError):
                S.system()


def test_installed_warp_is_not_upgraded():
    with (
        patch.object(S.shutil, "which", return_value="/bin/warp-cli"),
        patch.object(S, "run") as run,
    ):
        S.install_warp("Darwin", {})
        run.assert_not_called()


def test_macos_installs_with_existing_brew():
    def which(name):
        return (
            "/bin/brew" if name == "brew" else ("/bin/warp-cli" if installed else None)
        )

    installed = False

    def run(argv, **kwargs):
        nonlocal installed
        if argv[:2] == ["brew", "install"]:
            installed = True

    with (
        patch.object(S.shutil, "which", side_effect=which),
        patch.object(S, "ask", return_value=True),
        patch.object(S, "run", side_effect=run) as command,
    ):
        S.install_warp("Darwin", {})
    assert command.call_args_list[0].args[0] == [
        "brew",
        "install",
        "--cask",
        "cloudflare-warp",
    ]


def test_macos_without_brew_opens_guide_without_bootstrapping_brew():
    with (
        patch.object(S.shutil, "which", return_value=None),
        patch.object(S, "run") as run,
    ):
        with pytest.raises(S.SetupError, match="not be installed automatically"):
            S.install_warp("Darwin", {})
    assert run.call_args.args[0] == ["open", S.WARP_GUIDE]


def test_apt_download_key_and_install_are_separate_verified_steps():
    installed = False
    commands = []

    def run(argv, **kwargs):
        nonlocal installed
        commands.append(argv)
        if argv[0] == "curl":
            Path(argv[argv.index("--output") + 1]).write_bytes(b"fixture key")
        if argv[0] == "gpg":
            Path(argv[argv.index("--output") + 1]).write_bytes(b"fixture keyring")
        if argv == ["sudo", "apt-get", "install", "cloudflare-warp"]:
            installed = True

    with (
        patch.object(
            S.shutil,
            "which",
            side_effect=lambda name: "/bin/warp-cli" if installed else None,
        ),
        patch.object(S, "ask", return_value=True),
        patch.object(S, "run", side_effect=run),
        patch.object(S.Path, "exists", return_value=False),
    ):
        S.install_warp("Linux", {"VERSION_CODENAME": "noble"})
    curl = next(c for c in commands if c[0] == "curl")
    assert "--proto" in curl and "--fail" in curl and "--insecure" not in curl
    assert commands[-1] == ["sudo", "systemctl", "start", "warp-svc"]


def test_failed_key_download_stops_before_repository_install():
    commands = []

    def run(argv, **kwargs):
        commands.append(argv)
        if argv[0] == "curl":
            raise S.SetupError("download failed")

    with (
        patch.object(S.shutil, "which", return_value=None),
        patch.object(S, "ask", return_value=True),
        patch.object(S, "run", side_effect=run),
    ):
        with pytest.raises(S.SetupError, match="download failed"):
            S.install_warp("Linux", {"VERSION_CODENAME": "noble"})
    assert not any(c[:2] == ["sudo", "install"] for c in commands)


def test_registration_schema_from_installed_client():
    assert (
        S.registration_team({"account": {"type": "team", "organization": "dphispace"}})
        == S.TEAM
    )
    with pytest.raises(S.SetupError):
        S.registration_team({"unknown": True})


def test_other_organization_is_never_replaced():
    with (
        patch.object(
            S, "warp_json", return_value={"account": {"organization": "other"}}
        ),
        patch.object(S, "run") as run,
    ):
        with pytest.raises(S.SetupError, match="another organization"):
            S.enroll()
    run.assert_not_called()


def test_existing_enrollment_connects_without_registration_new():
    with (
        patch.object(
            S,
            "warp_json",
            side_effect=[
                {"account": {"organization": S.TEAM}},
                {"status": "Connected"},
            ],
        ),
        patch.object(S, "run") as run,
    ):
        S.enroll()
    assert run.call_args.args[0] == ["warp-cli", "--accept-tos", "connect"]


def test_browser_enrollment_verifies_callback_then_connects():
    with (
        patch.object(
            S,
            "warp_json",
            side_effect=[
                None,
                None,
                {"account": {"organization": S.TEAM}},
                {"status": "Connected"},
            ],
        ),
        patch.object(S, "run") as run,
        patch.object(S, "ask", return_value=True),
        patch.object(S.time, "sleep"),
        patch.object(S, "is_wsl", return_value=False),
    ):
        S.enroll(manual_callback=False)
    assert [c.args[0] for c in run.call_args_list] == [
        ["warp-cli", "--accept-tos", "registration", "new", S.TEAM],
        ["warp-cli", "--accept-tos", "connect"],
    ]


def test_callback_timeout_does_not_connect():
    with (
        patch.object(S, "warp_json", return_value=None),
        patch.object(S, "run") as run,
        patch.object(S, "ask", side_effect=[True, False]),
        patch.object(S, "is_wsl", return_value=False),
        patch.object(S, "submit_callback", return_value=False),
        patch.object(S.time, "monotonic", side_effect=[0, 121]),
    ):
        with pytest.raises(S.SetupError, match="Enrollment cancelled"):
            S.enroll(manual_callback=False)
    assert len(run.call_args_list) == 1


@pytest.mark.parametrize(
    "message,missing",
    [
        ("Missing registration", True),
        ("IPC connection refused", False),
        ("Terms not accepted", False),
    ],
)
def test_daemon_errors_are_not_missing_enrollment(message, missing):
    with patch.object(
        S, "run", return_value=SimpleNamespace(returncode=1, stdout="", stderr=message)
    ):
        if missing:
            assert S.warp_json("registration", "show") is None
        else:
            with pytest.raises(S.SetupError):
                S.warp_json("registration", "show")


def test_malformed_registration_is_not_replaced():
    with patch.object(
        S,
        "run",
        return_value=SimpleNamespace(returncode=0, stdout="invalid", stderr=""),
    ):
        with pytest.raises(S.SetupError):
            S.warp_json("registration", "show")


def test_ca_matches_repository_and_rejects_replacement(tmp_path):
    S.verify_ca(S.ROOT / "certs/omnicloud-platform-root-ca.crt")
    path = tmp_path / "bad.pem"
    path.write_text("not a certificate")
    with pytest.raises(S.SetupError):
        S.verify_ca(path)
    with patch.object(S, "CA_SHA256", "different"):
        with pytest.raises(S.SetupError, match="mismatch"):
            S.verify_ca(S.ROOT / "certs/omnicloud-platform-root-ca.crt")


def test_ground_uses_platform_ca_without_environment_proxies():
    response = Mock(status=200)
    response.read.return_value = b'{"status":"ok"}'
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    opener = Mock()
    opener.open.return_value = response
    with (
        patch.object(S.urllib.request, "build_opener", return_value=opener),
        patch.object(S.urllib.request, "ProxyHandler") as proxy,
    ):
        S.check_ground(S.ROOT / "certs/omnicloud-platform-root-ca.crt")
    proxy.assert_called_once_with({})
    opener.open.assert_called_once_with(S.ENDPOINT + "/health/ready", timeout=10)


def test_unreachable_ground_has_actionable_error():
    with patch.object(S.urllib.request, "build_opener") as build:
        build.return_value.open.side_effect = S.urllib.error.URLError("offline")
        with pytest.raises(S.SetupError, match="Check WARP"):
            S.check_ground(S.ROOT / "certs/omnicloud-platform-root-ca.crt")


def test_cli_reuses_environment_without_deleting_it(tmp_path):
    python = tmp_path / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    python.touch()
    with patch.object(S, "run") as run:
        assert S.install_cli(tmp_path) == tmp_path / ".venv/bin/omnicloud-cli"
    assert not any("venv" in c.args[0] for c in run.call_args_list)


def test_repeat_login_quotes_inputs_and_does_not_store_password(capsys):
    with (
        patch.object(S.os, "geteuid", return_value=1000),
        patch.object(S.sys.stdin, "isatty", return_value=True),
        patch.object(S.os, "umask"),
        patch.object(S, "system", return_value=("Darwin", {})),
        patch.object(S, "ask", return_value=True) as approval,
        patch.object(S, "install_warp"),
        patch.object(
            S,
            "enroll",
            side_effect=lambda **kwargs: (
                approval.assert_called_once_with(
                    "Do you agree to Cloudflare's terms to configure the client?"
                ),
                S.show("OK", "Cloudflare enrollment in dphispace verified; connected."),
            ),
        ),
        patch.object(S, "install_ca"),
        patch.object(S, "install_cli", return_value=Path("/tmp/a space/omnicloud-cli")),
        patch.object(S, "check_ground"),
        patch.object(
            S, "identity", side_effect=["user $(touch nope)", "tenant with space"]
        ),
        patch.object(S.os, "execve") as launch,
    ):
        S.main([])
    argv = launch.call_args.args[1]
    assert argv[1:3] == ["user $(touch nope)", "tenant with space"]
    assert argv[-1] == "--dev"
    assert launch.call_args.args[2]["SSL_CERT_FILE"].endswith(".crt")
    output = capsys.readouterr().out
    assert "'user $(touch nope)'" in output
    assert [
        line.split(" — ")[0] for line in output.splitlines() if line.startswith("STEP:")
    ] == [f"STEP: {number}/8" for number in range(1, 9)]
    assert output.count("verified; connected.") == 1
    assert "WARP connection verified" not in output


def test_command_deadline_and_nonzero_do_not_disclose_output():
    with patch.object(
        S.subprocess, "run", side_effect=subprocess.TimeoutExpired("warp-cli", 10)
    ):
        with pytest.raises(S.SetupError, match="timed out"):
            S.run(["warp-cli"])
    with patch.object(
        S.subprocess, "run", return_value=SimpleNamespace(returncode=1, stdout="secret")
    ):
        with pytest.raises(S.SetupError) as error:
            S.run(["warp-cli"], capture=True)
    assert "secret" not in str(error.value)


def test_missing_venv_support_offers_distribution_package(tmp_path):
    commands = []

    def run(argv, **kwargs):
        commands.append(argv)
        return SimpleNamespace(
            returncode=1 if argv[-1] == "import venv, ensurepip" else 0
        )

    with (
        patch.object(S, "run", side_effect=run),
        patch.object(S, "system", return_value=("Linux", {"ID": "ubuntu"})),
        patch.object(S, "ask", return_value=True),
    ):
        S.install_cli(tmp_path)
    assert ["sudo", "apt-get", "install", "python3-venv"] in commands
    assert any(argv[1:3] == ["-m", "venv"] for argv in commands)


def test_connection_timeout_does_not_disable_other_vpns():
    with (
        patch.object(
            S, "warp_json", return_value={"account": {"organization": S.TEAM}}
        ),
        patch.object(S, "run") as run,
        patch.object(S.time, "monotonic", side_effect=[0, 61]),
    ):
        with pytest.raises(S.SetupError, match="not disabled"):
            S.enroll()
    assert [call.args[0] for call in run.call_args_list] == [
        ["warp-cli", "--accept-tos", "connect"]
    ]


def removal_fixture(tmp_path):
    target = tmp_path / ".venv"
    target.mkdir()
    (target / "pyvenv.cfg").write_text("home = fixture")
    (target / "installed-cli").touch()
    (tmp_path / "test.dat").write_text("user data")
    return target


def test_uninstall_declined_preserves_everything(tmp_path):
    target = removal_fixture(tmp_path)
    with (
        patch.object(S, "check_no_running_cli"),
        patch.object(S, "apt_cleanup_files", return_value=[]),
        patch("builtins.input", return_value="no"),
        patch.object(S, "run") as run,
    ):
        with pytest.raises(S.SetupError, match="cancelled"):
            S.uninstall(tmp_path, "Linux")
    assert target.exists()
    run.assert_not_called()


def test_linux_full_uninstall_orders_purge_before_data_and_venv(tmp_path):
    target = removal_fixture(tmp_path)
    state = tmp_path / "warp-state"
    state.mkdir()
    logs = tmp_path / "warp-logs"
    logs.mkdir()
    source = tmp_path / "cloudflare-client.list"
    source.touch()
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        if "purge" in argv:
            assert target.exists()
        return SimpleNamespace(returncode=3 if "is-active" in argv else 0, stdout="")

    with (
        patch.object(S, "WARP_STATE", state),
        patch.object(S, "WARP_LOGS", logs),
        patch.object(S, "apt_cleanup_files", return_value=[source]),
        patch.object(S, "check_no_running_cli"),
        patch.object(S.shutil, "which", return_value="/bin/warp-cli"),
        patch("builtins.input", return_value="UNINSTALL"),
        patch.object(S, "run", side_effect=run),
    ):
        S.uninstall(tmp_path, "Linux")
    assert not target.exists()
    assert (tmp_path / "test.dat").read_text() == "user data"
    purge = calls.index(["sudo", "apt-get", "purge", "cloudflare-warp"])
    assert all(i > purge for i, c in enumerate(calls) if "rm" in c)
    assert not any("autoremove" in c for c in calls)


def test_failed_purge_keeps_environment_and_residual_state(tmp_path):
    target = removal_fixture(tmp_path)

    def run(argv, **kw):
        if "purge" in argv:
            raise S.SetupError("package removal failed")
        return SimpleNamespace(returncode=0, stdout="")

    with (
        patch.object(S, "check_no_running_cli"),
        patch.object(S, "apt_cleanup_files", return_value=[]),
        patch.object(S.shutil, "which", return_value=None),
        patch("builtins.input", return_value="UNINSTALL"),
        patch.object(S, "run", side_effect=run),
    ):
        with pytest.raises(S.SetupError, match="package removal failed"):
            S.uninstall(tmp_path, "Linux")
    assert target.exists()


@pytest.mark.parametrize("returncode", [0, 1])
def test_active_or_unverifiable_daemon_blocks_data_cleanup(tmp_path, returncode):
    target = removal_fixture(tmp_path)
    with (
        patch.object(S, "check_no_running_cli"),
        patch.object(S, "apt_cleanup_files", return_value=[]),
        patch.object(S.shutil, "which", return_value=None),
        patch("builtins.input", return_value="UNINSTALL"),
        patch.object(
            S, "run", return_value=SimpleNamespace(returncode=returncode, stdout="")
        ) as run,
    ):
        with pytest.raises(S.SetupError, match="daemon"):
            S.uninstall(tmp_path, "Linux")
    assert target.exists()
    assert not any("rm" in call.args[0] for call in run.call_args_list)


def test_symlinked_environment_refused(tmp_path):
    elsewhere = tmp_path / "user-files"
    elsewhere.mkdir()
    (tmp_path / ".venv").symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(S.SetupError, match="symlinked"):
        S.validate_venv(tmp_path)
    assert elsewhere.exists()


def test_unrecognized_directory_is_not_removed(tmp_path):
    (tmp_path / ".venv").mkdir()
    with pytest.raises(S.SetupError, match="recognized"):
        S.validate_venv(tmp_path)


def test_active_cli_refused_without_printing_command(tmp_path):
    command = str(tmp_path / ".venv/bin/omnicloud-cli") + " private-user private-tenant"
    with patch.object(S, "run", return_value=SimpleNamespace(stdout=command)):
        with pytest.raises(S.SetupError) as error:
            S.check_no_running_cli(tmp_path)
    assert "private-user" not in str(error.value)


def test_mac_brew_uninstall_and_no_shared_dependency_removal(tmp_path):
    target = removal_fixture(tmp_path)
    with (
        patch.object(S, "check_no_running_cli"),
        patch.object(
            S.shutil,
            "which",
            side_effect=lambda name: "/bin/brew" if name == "brew" else None,
        ),
        patch("builtins.input", return_value="UNINSTALL"),
        patch.object(S, "run", return_value=SimpleNamespace(returncode=0)) as run,
    ):
        S.uninstall(tmp_path, "Darwin")
    assert ["brew", "uninstall", "--cask", "--zap", "cloudflare-warp"] in [
        c.args[0] for c in run.call_args_list
    ]
    assert not target.exists()


def test_mac_vendor_uninstaller_without_homebrew(tmp_path):
    removal_fixture(tmp_path)
    uninstaller = tmp_path / "vendor-uninstall.sh"
    uninstaller.touch()
    with (
        patch.object(S, "MAC_UNINSTALL", uninstaller),
        patch.object(S, "check_no_running_cli"),
        patch.object(S.shutil, "which", return_value=None),
        patch("builtins.input", return_value="UNINSTALL"),
        patch.object(S, "run") as run,
    ):
        S.uninstall(tmp_path, "Darwin")
    run.assert_called_once_with([str(uninstaller)], timeout=None)


def test_custom_apt_entries_refused_before_any_removal(tmp_path):
    source = tmp_path / "source.list"
    source.write_text("deb https://other.example/ noble main\n")
    with (
        patch.object(S, "APT_SOURCE", source),
        patch.object(S, "APT_KEY", tmp_path / "key"),
    ):
        with pytest.raises(S.SetupError, match="custom entries"):
            S.apt_cleanup_files()


def test_relative_cli_entrypoint_with_absolute_venv_python_is_active(tmp_path):
    command = (
        str(tmp_path / ".venv/bin/python") + " .venv/bin/omnicloud-cli user tenant"
    )
    with patch.object(S, "run", return_value=SimpleNamespace(stdout=command)):
        with pytest.raises(S.SetupError, match="Close the OmniCloud CLI"):
            S.check_no_running_cli(tmp_path)


def test_standard_apt_source_is_recognized(tmp_path):
    source = tmp_path / "source.list"
    source.write_text(
        "deb [signed-by=/usr/share/keyrings/cloudflare-warp-archive-keyring.gpg] https://pkg.cloudflareclient.com/ noble main\n"
    )
    with (
        patch.object(S, "APT_SOURCE", source),
        patch.object(S, "APT_KEY", tmp_path / "key"),
    ):
        assert source in S.apt_cleanup_files()


@pytest.mark.parametrize(
    "release", [{"ID": "arch"}, {"ID": "omarchy", "ID_LIKE": "arch"}]
)
def test_arch_install_uses_existing_aur_helper_as_normal_user(release):
    installed = False

    def which(name):
        if name == "yay":
            return "/usr/bin/yay"
        if name == "warp-cli" and installed:
            return "/usr/bin/warp-cli"
        return None

    def run(argv, **kw):
        nonlocal installed
        if argv[0] == "/usr/bin/yay":
            installed = True

    with (
        patch.object(S.shutil, "which", side_effect=which),
        patch.object(S, "ask", return_value=True),
        patch.object(S, "run", side_effect=run) as command,
    ):
        S.install_warp("Linux", release)
    assert command.call_args_list[0].args[0] == [
        "/usr/bin/yay",
        "-S",
        "--needed",
        "cloudflare-warp-bin",
    ]
    assert not any("apt-get" in c.args[0] for c in command.call_args_list)


def test_arch_without_aur_helper_is_actionable():
    with (
        patch.object(S.shutil, "which", return_value=None),
        patch.object(S, "run") as run,
    ):
        with pytest.raises(S.SetupError, match="AUR helper"):
            S.install_warp("Linux", {"ID": "arch"})
    run.assert_not_called()


@pytest.mark.parametrize(
    "release", [{"ID": "arch"}, {"ID": "omarchy", "ID_LIKE": "arch"}]
)
def test_arch_full_uninstall_uses_pacman_and_never_apt(tmp_path, release):
    target = removal_fixture(tmp_path)

    def run(argv, **kw):
        return SimpleNamespace(returncode=3 if "is-active" in argv else 0, stdout="")

    with (
        patch.object(S, "arch_warp_packages", return_value=["cloudflare-warp-bin"]),
        patch.object(S, "check_no_running_cli"),
        patch.object(S.shutil, "which", return_value="/usr/bin/warp-cli"),
        patch.object(S, "WARP_STATE", tmp_path / "state"),
        patch.object(S, "WARP_LOGS", tmp_path / "logs"),
        patch("builtins.input", return_value="UNINSTALL"),
        patch.object(S, "run", side_effect=run) as command,
        patch.object(S, "apt_cleanup_files") as apt,
    ):
        S.uninstall(tmp_path, "Linux", release)
    apt.assert_not_called()
    assert ["sudo", "pacman", "-R", "--nosave", "cloudflare-warp-bin"] in [
        c.args[0] for c in command.call_args_list
    ]
    assert not target.exists()
    assert not any("apt-get" in c.args[0] for c in command.call_args_list)


def test_arch_package_query_distinguishes_missing_from_error():
    def run(argv, **kw):
        return SimpleNamespace(
            returncode=0 if argv[-1] == "cloudflare-warp-bin" else 1,
            stdout="cloudflare-warp-bin\n",
        )

    with patch.object(S, "run", side_effect=run):
        assert S.arch_warp_packages() == ["cloudflare-warp-bin"]
    with patch.object(S, "run", return_value=SimpleNamespace(returncode=2, stdout="")):
        with pytest.raises(S.SetupError, match="pacman database"):
            S.arch_warp_packages()


@pytest.mark.parametrize(
    "release,arch",
    [
        ({"ID": "ubuntu"}, False),
        ({"ID": "debian"}, False),
        ({"ID": "arch"}, True),
        ({"ID": "omarchy", "ID_LIKE": "arch"}, True),
    ],
)
def test_system_ca_install(tmp_path, release, arch):
    target = tmp_path / "anchor.crt"
    ca = S.ROOT / "certs/omnicloud-platform-root-ca.crt"
    with (
        patch.object(S, "CA_ARCH", target),
        patch.object(S, "CA_DEBIAN", target),
        patch.object(S, "ask", return_value=True),
        patch.object(S, "run") as run,
    ):
        S.install_ca(ca, "Linux", release)
    assert run.call_args_list[0].args[0] == [
        "sudo",
        "install",
        "-Dm0644",
        str(ca),
        str(target),
    ]
    assert run.call_args_list[1].args[0] == [
        "sudo",
        "update-ca-trust" if arch else "update-ca-certificates",
    ]


@pytest.mark.parametrize(
    "existing", ["identical", "different", "symlink", "decline", "refresh_failure"]
)
def test_system_ca_existing_and_failures(tmp_path, existing):
    ca = S.ROOT / "certs/omnicloud-platform-root-ca.crt"
    target = tmp_path / "anchor.crt"
    if existing in ("identical", "refresh_failure"):
        target.write_bytes(ca.read_bytes())
    elif existing == "different":
        target.write_text("other CA")
    elif existing == "symlink":
        target.symlink_to(ca)
    with (
        patch.object(S, "CA_DEBIAN", target),
        patch.object(S, "ask", return_value=False) as ask,
        patch.object(S, "run") as run,
    ):
        if existing == "refresh_failure":
            run.side_effect = S.SetupError("refresh failed")
        if existing == "identical":
            S.install_ca(ca, "Linux", {"ID": "ubuntu"})
            ask.assert_not_called()
            run.assert_called_once_with(["sudo", "update-ca-certificates"])
        else:
            with pytest.raises(S.SetupError):
                S.install_ca(ca, "Linux", {"ID": "ubuntu"})
            if existing != "refresh_failure":
                run.assert_not_called()


@pytest.mark.parametrize(
    "url,valid",
    [
        (
            "com.cloudflare.warp://dphispace.cloudflareaccess.com/auth?token=secret",
            True,
        ),
        ("com.cloudflare.warp://other.cloudflareaccess.com/auth?token=secret", False),
        ("https://dphispace.cloudflareaccess.com/auth?token=secret", False),
        ("com.cloudflare.warp://dphispace.cloudflareaccess.com/auth?token=", False),
        (
            "com.cloudflare.warp://dphispace.cloudflareaccess.com/wrong?token=secret",
            False,
        ),
        ("broken secret", False),
    ],
)
def test_callback_validation_and_secrecy(url, valid, capsys):
    with (
        patch.object(S.getpass, "getpass", return_value=url),
        patch.object(S, "run", return_value=SimpleNamespace(returncode=0)) as run,
    ):
        assert S.submit_callback() is valid
    assert run.call_count == int(valid)
    assert "secret" not in str(capsys.readouterr())
    if valid:
        assert run.call_args.kwargs["capture"] is True


@pytest.mark.parametrize("retry", [False, True])
def test_wsl_callback_and_retry(retry, capsys):
    team = {"organization": S.TEAM}
    replies = (
        [None, None, None, None, team, {"status": "Connected"}]
        if retry
        else [None, None, team, {"status": "Connected"}]
    )
    commands = []

    def run(argv, **kwargs):
        commands.append(argv)
        return SimpleNamespace(
            returncode=1
            if argv[3:4] == ["token"] and retry and len(commands) == 2
            else 0,
            stdout="secret",
            stderr="secret",
        )

    with (
        patch.object(S, "warp_json", side_effect=replies),
        patch.object(S, "is_wsl", return_value=True),
        patch.object(S, "ask", return_value=True),
        patch("builtins.input", side_effect=AssertionError("Unexpected menu prompt")),
        patch.object(
            S.getpass,
            "getpass",
            return_value="com.cloudflare.warp://dphispace.cloudflareaccess.com/auth?token=secret",
        ),
        patch.object(S, "run", side_effect=run),
    ):
        S.enroll()
    assert commands[-1] == ["warp-cli", "--accept-tos", "connect"]
    assert "secret" not in str(capsys.readouterr())


def test_wsl_cancel_does_not_connect():
    with (
        patch.object(S, "warp_json", return_value=None),
        patch.object(S, "is_wsl", return_value=True),
        patch.object(S, "ask", side_effect=[True, False]),
        patch.object(S, "submit_callback", return_value=False),
        patch.object(S, "run") as run,
    ):
        with pytest.raises(S.SetupError, match="cancelled"):
            S.enroll()
    assert len(run.call_args_list) == 1


@pytest.mark.parametrize(
    "restart,success", [(False, True), (True, True), (True, False)]
)
def test_warp_service_separate_from_gui(restart, success, capsys):
    replies = (
        [SimpleNamespace(returncode=0)]
        if not restart
        else [
            SimpleNamespace(returncode=3),
            SimpleNamespace(returncode=0),
            SimpleNamespace(returncode=0 if success else 3),
        ]
    )
    with (
        patch.object(S.shutil, "which", return_value="/bin/systemctl"),
        patch.object(S, "ask", return_value=True),
        patch.object(S, "run", side_effect=replies) as run,
    ):
        if success:
            S.ensure_warp_service("Linux")
            assert "GUI is not required" in capsys.readouterr().out
        else:
            with pytest.raises(S.SetupError, match="service check failed"):
                S.ensure_warp_service("Linux")
    commands = [c.args[0] for c in run.call_args_list]
    assert all("warp-svc" in c for c in commands)
    if restart:
        assert ["sudo", "systemctl", "start", "warp-svc"] in commands


def test_service_start_declined_before_enrollment():
    with (
        patch.object(S.shutil, "which", return_value="/bin/systemctl"),
        patch.object(S, "ask", return_value=False),
        patch.object(S, "run", return_value=SimpleNamespace(returncode=3)) as run,
    ):
        with pytest.raises(S.SetupError, match="declined"):
            S.ensure_warp_service("Linux")
    assert run.call_count == 1


def test_wsl_without_systemd_is_actionable():
    with (
        patch.object(S.shutil, "which", return_value=None),
        patch.object(S, "run") as run,
    ):
        with pytest.raises(S.SetupError, match="enable systemd"):
            S.ensure_warp_service("Linux")
    run.assert_not_called()


def test_ubuntu_callback_is_immediate_and_instructions_precede_browser(capsys):
    def run(argv, **kwargs):
        if "new" in argv:
            assert "Decline Open Link" in capsys.readouterr().out
        assert argv[0] == "warp-cli"
        assert kwargs.get("capture") is True
        return SimpleNamespace(returncode=0)

    with (
        patch.object(S.platform, "system", return_value="Linux"),
        patch.object(S, "is_wsl", return_value=False),
        patch.object(S, "ask", return_value=True),
        patch.object(
            S,
            "warp_json",
            side_effect=[None, None, {"organization": S.TEAM}, {"status": "Connected"}],
        ),
        patch.object(S, "run", side_effect=run),
        patch("builtins.input", side_effect=AssertionError("Unexpected menu prompt")),
        patch.object(
            S.getpass,
            "getpass",
            return_value="com.cloudflare.warp://dphispace.cloudflareaccess.com/auth?token=secret",
        ),
        patch.object(S.time, "sleep") as sleep,
    ):
        S.enroll()
    sleep.assert_not_called()
    assert "secret" not in capsys.readouterr().out


def test_no_color_and_plain_redirected_output(capsys):
    with (
        patch.dict(S.os.environ, {"NO_COLOR": "1"}),
        patch.object(S.sys.stdout, "isatty", return_value=True),
    ):
        S.step(1, "Check platform")
        S.show("OK", "Ready")
        S.show("ERROR", "Stopped", error=True)
    result = capsys.readouterr()
    assert "\033" not in result.out + result.err
    assert "STEP: 1/8" in result.out
    assert "OK: Ready" in result.out
    assert "ERROR: Stopped" in result.err


@pytest.mark.skipif(os.name != "posix", reason="requires a POSIX terminal")
def test_callback_terminal_input_is_hidden():
    import errno
    import pty
    import select
    import time

    master, slave = pty.openpty()
    script = """
import importlib.util, sys
from types import SimpleNamespace
spec=importlib.util.spec_from_file_location("setup",sys.argv[1])
s=importlib.util.module_from_spec(spec);spec.loader.exec_module(s)
s.run=lambda *args,**kwargs: SimpleNamespace(returncode=0)
assert s.submit_callback()
print("CALLBACK_ACCEPTED")
"""
    child = subprocess.Popen(
        [
            str(Path(S.sys.executable)),
            "-c",
            script,
            str(S.ROOT / "scripts/setup_client.py"),
        ],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        start_new_session=True,
    )
    os.close(slave)
    output = b""
    sent = False
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if select.select([master], [], [], 0.1)[0]:
                try:
                    data = os.read(master, 65536)
                except OSError as error:
                    if error.errno == errno.EIO:
                        break
                    raise
                if not data:
                    break
                output += data
                if not sent and b"Callback URL (hidden):" in output:
                    os.write(
                        master,
                        b"com.cloudflare.warp://dphispace.cloudflareaccess.com/auth?token=terminal-secret\n",
                    )
                    sent = True
            if child.poll() is not None:
                break
        assert child.wait(timeout=2) == 0
        assert b"CALLBACK_ACCEPTED" in output
        assert b"terminal-secret" not in output
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        os.close(master)


@pytest.mark.parametrize(
    "columns,terminal,uninstall,no_color,full",
    [
        (160, True, False, False, True),
        (160, True, True, True, True),
        (80, True, False, False, False),
        (0, True, False, False, False),
        (160, False, False, False, False),
    ],
)
def test_setup_banner_adapts_to_output(
    columns, terminal, uninstall, no_color, full, capsys
):
    with (
        patch.object(S.sys.stdout, "isatty", return_value=terminal),
        patch.object(
            S.shutil, "get_terminal_size", return_value=os.terminal_size((columns, 24))
        ),
        patch.dict(S.os.environ, {"NO_COLOR": "1"} if no_color else {}),
    ):
        S.banner(uninstall=uninstall)
    output = capsys.readouterr().out
    artwork = (S.ROOT / "scripts/setup-banner.txt").read_text()
    assert output == (artwork if full else "DPHI SPACE\n") + (
        "OmniCloud uninstall\n" if uninstall else "OmniCloud setup\n"
    )
    assert "\033" not in output


def test_banner_unknown_terminal_width_uses_compact_title(capsys):
    with (
        patch.object(S.sys.stdout, "isatty", return_value=True),
        patch.dict(S.os.environ, {}, clear=True),
        patch.object(S.os, "get_terminal_size", side_effect=OSError),
    ):
        S.banner()
    assert capsys.readouterr().out == "DPHI SPACE\nOmniCloud setup\n"
