"""macOS onboarding fixtures; never alter Cloudflare or launch real programs."""

import importlib.util
import os
import plistlib
from pathlib import Path
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "macos_setup", ROOT / "scripts/setup_client.py"
)
S = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(S)


@pytest.fixture
def mac(tmp_path, monkeypatch):
    monkeypatch.setattr(
        S, "save_login", Mock(return_value=tmp_path / "client.local.json")
    )
    monkeypatch.setattr(S, "ensure_dns_tools", Mock())
    monkeypatch.setattr(S, "check_network_overlap", Mock())
    monkeypatch.setattr(S, "verify_warp_policy", Mock())
    monkeypatch.setattr(S, "MAC_WARP_MDM", tmp_path / "Cloudflare/mdm.xml")
    monkeypatch.setattr(S, "MAC_WARP_PROFILE", tmp_path / "managed.plist")
    monkeypatch.setattr(S, "MAC_WARP_APP", tmp_path / "Cloudflare WARP.app")
    monkeypatch.setattr(S.shutil, "which", Mock(return_value=None))
    monkeypatch.setattr(S, "run", Mock())
    monkeypatch.setattr(S, "ask", Mock(return_value=True))
    monkeypatch.setattr(S, "warp_json", Mock(return_value=None))
    return S


def config_file(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


@pytest.mark.parametrize("arch", ["arm64", "x86_64"])
def test_fresh_configuration_before_install_and_launch(mac, monkeypatch, arch):
    events = []
    monkeypatch.setattr(mac, "system", lambda: ("Darwin", {}))
    monkeypatch.setattr(mac.os, "geteuid", lambda: 1000)
    monkeypatch.setattr(mac.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(mac.os, "umask", Mock())
    monkeypatch.setattr(mac, "banner", Mock())
    monkeypatch.setattr(mac, "install_ca", Mock())
    monkeypatch.setattr(mac, "configure_hostname", Mock())
    monkeypatch.setattr(mac, "check_ground", Mock())
    monkeypatch.setattr(mac, "ensure_warp_service", Mock())
    monkeypatch.setattr(
        mac, "install_cli", Mock(return_value=Path("/tmp/fixture cli/omnicloud-cli"))
    )
    monkeypatch.setattr(mac, "identity", Mock(side_effect=["alice", "tenant"]))
    monkeypatch.setattr(mac.os, "execve", Mock())
    monkeypatch.setattr(mac.platform, "machine", lambda: arch)
    mac.ask.side_effect = lambda message: (
        events.append("terms" if "terms" in message else "approval") or True
    )

    def command(argv, **kwargs):
        if "--manage-macos-warp" in argv:
            events.append("configuration")
        elif argv[:1] == ["open"]:
            events.append("launch")

    mac.run.side_effect = command
    monkeypatch.setattr(mac, "install_warp", lambda *args: events.append("install"))
    monkeypatch.setattr(mac, "enroll", lambda: events.append("enroll"))
    mac.main([])
    assert events == [
        "terms",
        "approval",
        "configuration",
        "install",
        "launch",
        "enroll",
    ]


def test_terms_refusal_precedes_configuration_or_install(mac, monkeypatch):
    monkeypatch.setattr(mac, "system", lambda: ("Darwin", {}))
    monkeypatch.setattr(mac.os, "geteuid", lambda: 1000)
    monkeypatch.setattr(mac.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(mac.os, "umask", Mock())
    monkeypatch.setattr(mac, "install_ca", Mock())
    install = Mock()
    monkeypatch.setattr(mac, "install_warp", install)
    mac.ask.return_value = False
    with pytest.raises(mac.SetupError, match="terms"):
        mac.main([])
    install.assert_not_called()
    mac.run.assert_not_called()


def test_configuration_approval_required(mac):
    mac.ask.return_value = False
    with pytest.raises(mac.SetupError, match="declined"):
        mac.prepare_macos_warp()
    mac.run.assert_not_called()


@pytest.mark.parametrize("state", ["correct", "other", "unknown", "unreachable"])
def test_existing_registration_is_preserved(mac, state):
    mac.shutil.which.return_value = "/usr/local/bin/warp-cli"
    if state == "unreachable":
        mac.warp_json.side_effect = mac.SetupError("daemon unavailable")
    else:
        mac.warp_json.return_value = (
            {"organization": "dphispace" if state == "correct" else "other"}
            if state != "unknown"
            else {}
        )
    if state == "correct":
        assert mac.prepare_macos_warp() is False
    else:
        with pytest.raises(mac.SetupError):
            mac.prepare_macos_warp()
    mac.run.assert_not_called()
    mac.ask.assert_not_called()


@pytest.mark.parametrize("file_type", ["mdm", "xml", "binary"])
def test_correct_existing_configuration_with_extra_settings_is_reused(mac, file_type):
    settings = {
        "organization": "dphispace",
        "onboarding": True,
        "support_url": "https://example.test",
    }
    payload = (
        b"<dict><key>organization</key><string>dphispace</string><key>onboarding</key><true/></dict>"
        if file_type == "mdm"
        else plistlib.dumps(
            settings,
            fmt=plistlib.FMT_BINARY if file_type == "binary" else plistlib.FMT_XML,
        )
    )
    path = mac.MAC_WARP_MDM if file_type == "mdm" else mac.MAC_WARP_PROFILE
    config_file(path, payload)
    assert mac.prepare_macos_warp() is True
    assert path.read_bytes() == payload
    mac.run.assert_not_called()
    mac.ask.assert_not_called()


@pytest.mark.parametrize(
    "payload",
    [
        b"broken",
        b"<dict/>",
        b"<array/>",
        b"<dict><key>organization</key><string>other</string></dict>",
        plistlib.dumps({"configs": [{"organization": "dphispace"}]}),
    ],
)
def test_unrecognized_or_conflicting_configuration_stops_without_changes(mac, payload):
    config_file(mac.MAC_WARP_MDM, payload)
    with pytest.raises(mac.SetupError):
        mac.prepare_macos_warp()
    mac.run.assert_not_called()
    assert mac.MAC_WARP_MDM.read_bytes() == payload


def test_symlink_configuration_refused(mac, tmp_path):
    target = tmp_path / "elsewhere"
    target.write_bytes(mac.MAC_WARP_CONFIG)
    mac.MAC_WARP_MDM.parent.mkdir()
    mac.MAC_WARP_MDM.symlink_to(target)
    with pytest.raises(mac.SetupError, match="symlinked"):
        mac.prepare_macos_warp()
    with pytest.raises(mac.SetupError, match="symlinked"):
        mac.edit_macos_warp_config("add", mac.MAC_WARP_MDM)
    assert target.read_bytes() == mac.MAC_WARP_CONFIG


def test_writer_is_exclusive_idempotent_and_cleanup_only_owns_exact_file(mac):
    path = mac.MAC_WARP_MDM
    mac.edit_macos_warp_config("add", path)
    assert path.read_bytes() == mac.MAC_WARP_CONFIG
    assert path.stat().st_uid == os.geteuid()
    assert path.stat().st_mode & 0o777 == 0o644
    inode = path.stat().st_ino
    mac.edit_macos_warp_config("add", path)
    assert path.stat().st_ino == inode
    assert mac.prepare_macos_warp() is True
    mac.ask.assert_not_called()
    mac.run.assert_not_called()
    path.write_bytes(mac.MAC_WARP_CONFIG + b"<!-- edited -->\n")
    mac.remove_macos_warp_config()
    mac.run.assert_not_called()
    mac.edit_macos_warp_config("remove", path)
    assert path.exists()
    path.write_bytes(mac.MAC_WARP_CONFIG)
    mac.remove_macos_warp_config()
    assert mac.run.call_args.args[0][-2:] == ["--manage-macos-warp", "remove"]
    mac.edit_macos_warp_config("remove", path)
    assert not path.exists()


def test_existing_app_without_cli_needs_manual_start_and_cli_repair(mac):
    mac.MAC_WARP_APP.mkdir()
    with pytest.raises(mac.SetupError, match="warp-cli is unavailable"):
        mac.prepare_macos_warp()
    mac.run.assert_not_called()
