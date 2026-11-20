"""Installer fixtures never invoke sudo or access the network."""

import importlib.util
import os
import shlex
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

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
    script = (S.ROOT / "scripts/setup.sh").read_text()
    metadata = tmp_path / "os-release"
    metadata.write_text("\n".join(f"{k}={shlex.quote(v)}" for k, v in release.items()))
    script = script.replace(". /etc/os-release", f". {shlex.quote(str(metadata))}")
    script = script.replace('[[ "$EUID" -eq 0 ]]', "false")
    script = script.replace("[[ ! -t 0 ]]", "false")
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    bootstrap = scripts / "setup.sh"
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


def test_cli_reuses_environment_without_deleting_it(tmp_path):
    python = tmp_path / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    python.touch()
    with patch.object(S, "run") as run:
        assert S.install_cli(tmp_path) == tmp_path / ".venv/bin/omnicloud-cli"
    assert not any("venv" in c.args[0] for c in run.call_args_list)


def test_setup_reuses_install_without_writing_login_profile(capsys, tmp_path):
    fixture_cli = tmp_path / "checkout with spaces" / "omnicloud-cli"
    with (
        patch.object(S, "ROOT", tmp_path),
        patch.object(S, "banner"),
        patch.object(S.os, "geteuid", return_value=1000),
        patch.object(S.sys.stdin, "isatty", return_value=True),
        patch.object(S.os, "umask"),
        patch.object(S, "system", return_value=("Darwin", {})),
        patch.object(S, "install_cli", return_value=fixture_cli),
        patch.object(S.os, "execve") as launch,
    ):
        S.main([])
    launch.assert_called_once_with(
        str(fixture_cli), [str(fixture_cli), "--endpoint", S.ENDPOINT], dict(os.environ)
    )
    assert not (tmp_path / "config/client.local.json").exists()
    assert "public Keycloak device sign-in" in capsys.readouterr().out


def test_command_deadline_and_nonzero_do_not_disclose_output():
    with patch.object(
        S.subprocess, "run", side_effect=subprocess.TimeoutExpired("installer", 10)
    ):
        with pytest.raises(S.SetupError, match="timed out"):
            S.run(["installer"])
    with patch.object(
        S.subprocess, "run", return_value=SimpleNamespace(returncode=1, stdout="secret")
    ):
        with pytest.raises(S.SetupError) as error:
            S.run(["installer"], capture=True)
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
        patch("builtins.input", return_value="no"),
        patch.object(S, "run") as run,
    ):
        with pytest.raises(S.SetupError, match="cancelled"):
            S.uninstall(tmp_path)
    assert target.exists()
    run.assert_not_called()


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


def test_relative_cli_entrypoint_with_absolute_venv_python_is_active(tmp_path):
    command = (
        str(tmp_path / ".venv/bin/python") + " .venv/bin/omnicloud-cli user tenant"
    )
    with patch.object(S, "run", return_value=SimpleNamespace(stdout=command)):
        with pytest.raises(S.SetupError, match="Close the OmniCloud CLI"):
            S.check_no_running_cli(tmp_path)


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
    assert "STEP: 1/2" in result.out
    assert "OK: Ready" in result.out
    assert "ERROR: Stopped" in result.err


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


def test_uninstall_removes_only_checkout_environment(tmp_path):
    target = removal_fixture(tmp_path)
    config = tmp_path / "client.local.json"
    config.write_text("{}")
    with (
        patch("builtins.input", return_value="UNINSTALL"),
        patch.object(S, "run", return_value=SimpleNamespace(stdout="")) as run,
    ):
        S.uninstall(tmp_path)
    run.assert_called_once_with(["ps", "-axo", "command="], capture=True)
    assert not target.exists()
    assert (tmp_path / "test.dat").read_text() == "user data"
    assert config.read_text() == "{}"


def test_fresh_cli_install(tmp_path):
    with patch.object(S, "run", return_value=SimpleNamespace(returncode=0)) as run:
        assert S.install_cli(tmp_path) == tmp_path / ".venv/bin/omnicloud-cli"
    commands = [c.args[0] for c in run.call_args_list]
    assert commands[1][1:3] == ["-m", "venv"]
    assert commands[-1][1:5] == ["-m", "pip", "install", "-e"]
