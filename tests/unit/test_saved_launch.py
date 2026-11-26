import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "saved_setup", ROOT / "scripts/setup_client.py"
)
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


def test_login_replaces_profile_without_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("KEYCLOAK_PASSWORD", "do-not-persist")
    path = setup.save_login(tmp_path, "first", "one")
    path.chmod(0o644)
    setup.save_login(tmp_path, "second $(echo nope)", "tenant with spaces")
    assert json.loads(path.read_text()) == {
        "username": "second $(echo nope)",
        "tenant": "tenant with spaces",
        "endpoint": setup.ENDPOINT,
        "mode": "realistic",
    }
    assert path.stat().st_mode & 0o777 == 0o600
    assert "do-not-persist" not in path.read_text()
    assert list(path.parent.iterdir()) == [path]


@pytest.mark.parametrize("missing", ["config", "installation", None])
def test_launcher_paths_and_arguments(tmp_path, missing):
    root = tmp_path / "checkout with spaces $(echo no)"
    root.mkdir()
    launcher = root / "run.sh"
    shutil.copy2(ROOT / "run.sh", launcher)
    if missing != "config":
        setup.save_login(root, "user", "tenant")
    if missing != "installation":
        cli = root / ".venv/bin/omnicloud-cli"
        cli.parent.mkdir(parents=True)
        cli.write_text(
            f"#!{sys.executable}\nimport json, os, sys\nprint(json.dumps([sys.argv[1:], os.environ.get('KEYCLOAK_PASSWORD')]))\n"
        )
        cli.chmod(0o700)
    args = [
        "--mode",
        "dev",
        "--request-timeout",
        "9",
        "$(touch nope)",
        "a b",
        "",
        "--json",
    ]
    result = subprocess.run(
        [str(launcher), *args],
        cwd=tmp_path,
        env={**os.environ, "KEYCLOAK_PASSWORD": "environment-secret"},
        capture_output=True,
        text=True,
    )
    if missing == "installation":
        assert result.returncode == 1
        assert "Run setup first:" in result.stderr and "setup.sh" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        forwarded, secret = json.loads(result.stdout)
        assert forwarded == args
        assert secret == "environment-secret"
    assert not (tmp_path / "nope").exists()


@pytest.mark.parametrize(
    "environment,release,package,manager",
    [
        ({"WAYLAND_DISPLAY": "wayland-1"}, {"ID": "debian"}, "wl-clipboard", "apt-get"),
        ({"DISPLAY": ":0"}, {"ID": "ubuntu"}, "xclip", "apt-get"),
    ],
)
@pytest.mark.parametrize("approved", [False, True])
def test_clipboard_package_approval(
    monkeypatch, environment, release, package, manager, approved
):
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    for key, value in environment.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(setup.shutil, "which", lambda _: None)
    ask, run = Mock(return_value=approved), Mock()
    monkeypatch.setattr(setup, "ask", ask)
    monkeypatch.setattr(setup, "run", run)
    setup.install_clipboard("Linux", release)
    assert package in ask.call_args.args[0]
    if approved:
        assert run.call_args.args[0][:2] == ["sudo", manager]
        assert package in run.call_args.args[0]
    else:
        run.assert_not_called()


@pytest.mark.parametrize("case", ["installed", "headless", "arch", "failure"])
def test_optional_clipboard_setup_keeps_launch_available(monkeypatch, case):
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    if case != "headless":
        monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    helper_path = "/usr/bin/wl-copy" if case == "installed" else None
    monkeypatch.setattr(setup.shutil, "which", lambda _: helper_path)
    ask = Mock(return_value=True)
    run = Mock(side_effect=setup.SetupError("Package installation failed."))
    monkeypatch.setattr(setup, "ask", ask)
    monkeypatch.setattr(setup, "run", run)
    setup.install_clipboard("Linux", {"ID": "arch" if case == "arch" else "debian"})
    if case == "failure":
        ask.assert_called_once()
        run.assert_called_once()
    else:
        ask.assert_not_called()
        run.assert_not_called()
