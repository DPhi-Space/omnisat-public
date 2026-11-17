"""Portable setup fixtures: no real DNS, sudo or host configuration changes."""

import importlib.util
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "portable_setup", ROOT / "scripts/setup_client.py"
)
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)


def test_hosts_rerun_comments_and_ownership():
    original = "127.0.0.1 localhost\n# 1.2.3.4 ground.dphispace.com\n"
    updated = S.hosts_contents(original, "add")
    assert updated.count(S.HOSTS_ENTRY) == 1
    assert S.hosts_contents(updated, "add") == updated
    assert S.hosts_contents(updated, "remove") == original
    admin = "192.168.50.250 ground.dphispace.com other-name # admin\n"
    assert S.hosts_contents(admin, "add") == admin
    assert S.hosts_contents(admin, "remove") == admin
    edited = updated.replace("192.168.50.250", "192.168.50.251")
    assert S.hosts_contents(edited, "remove") == edited
    with pytest.raises(S.SetupError, match="Conflicting"):
        S.hosts_contents(edited, "add")
    with pytest.raises(S.SetupError, match="Conflicting"):
        S.hosts_contents(updated + "127.0.0.2 ground.dphispace.com\n", "add")


def test_edit_preserves_inode_permissions_and_unrelated_text(tmp_path):
    hosts = tmp_path / "hosts"
    hosts.write_text("127.0.0.1 localhost\n")
    hosts.chmod(0o640)
    stat = hosts.stat()
    S.edit_hosts("add", hosts)
    S.edit_hosts("add", hosts)
    assert hosts.stat().st_ino == stat.st_ino
    assert hosts.stat().st_mode == stat.st_mode
    assert hosts.read_text().count(S.HOSTS_ENTRY) == 1
    S.edit_hosts("remove", hosts)
    assert hosts.read_text() == "127.0.0.1 localhost\n"


@pytest.mark.parametrize("resolves", [True, False])
def test_dns_failure_never_offers_hosts_workaround(tmp_path, monkeypatch, resolves):
    hosts = tmp_path / "hosts"
    hosts.write_text("127.0.0.1 localhost\n")
    monkeypatch.setattr(S, "HOSTS", hosts)
    monkeypatch.setattr(
        S,
        "dns_addresses",
        Mock(return_value={S.ENDPOINT_IP})
        if resolves
        else Mock(side_effect=S.SetupError("DNS rejected")),
    )
    monkeypatch.setattr(
        S.socket,
        "getaddrinfo",
        Mock(return_value=[(2, 1, 6, "", (S.ENDPOINT_IP, 443))]),
    )
    ask, run = Mock(), Mock()
    monkeypatch.setattr(S, "ask", ask)
    monkeypatch.setattr(S, "run", run)
    if resolves:
        S.configure_hostname()
    else:
        with pytest.raises(S.SetupError, match="DNS rejected"):
            S.configure_hostname()
    ask.assert_not_called()
    run.assert_not_called()
    assert hosts.read_text() == "127.0.0.1 localhost\n"


def test_conflict_is_not_silently_replaced(tmp_path, monkeypatch):
    hosts = tmp_path / "hosts"
    original = "127.0.0.2 ground.dphispace.com\n"
    hosts.write_text(original)
    monkeypatch.setattr(S, "HOSTS", hosts)
    run = Mock()
    monkeypatch.setattr(S, "run", run)
    with pytest.raises(S.SetupError, match="Conflicting"):
        S.configure_hostname()
    run.assert_not_called()
    assert hosts.read_text() == original


def test_uninstall_only_offers_owned_entry(tmp_path, monkeypatch):
    hosts = tmp_path / "hosts"
    monkeypatch.setattr(S, "HOSTS", hosts)
    ask, run = Mock(return_value=True), Mock()
    monkeypatch.setattr(S, "ask", ask)
    monkeypatch.setattr(S, "run", run)
    for text in (
        "192.168.50.250 ground.dphispace.com\n",
        S.HOSTS_ENTRY + " edited\n",
    ):
        hosts.write_text(text)
        S.remove_hostname()
    ask.assert_not_called()
    hosts.write_text(S.HOSTS_ENTRY + "\n")
    S.remove_hostname()
    assert run.call_args.args[0][-1] == "remove"


@pytest.mark.parametrize(
    "answer,valid",
    [
        ("192.168.50.250\n", True),
        ("alias.example.\n192.168.50.250\n", True),
        ("", False),
        ("192.168.50.251\n", False),
        ("192.168.50.250\n1.2.3.4\n", False),
    ],
)
def test_dns_queries_configured_resolver_independently_of_hosts(
    monkeypatch, answer, valid
):
    monkeypatch.setattr(S.shutil, "which", Mock(return_value="/usr/bin/dig"))
    run = Mock(return_value=Mock(stdout=answer))
    monkeypatch.setattr(S, "run", run)
    if valid:
        assert S.dns_addresses() == {S.ENDPOINT_IP}
    else:
        with pytest.raises(S.SetupError, match="Ground DNS"):
            S.dns_addresses()
    assert run.call_args.args[0] == [
        "dig",
        "+time=3",
        "+tries=1",
        "+short",
        S.ENDPOINT_HOST,
        "A",
    ]


@pytest.mark.parametrize(
    "mode,valid",
    [
        ("TunnelOnly", True),
        ("WarpWithDnsOverHttps", False),
        ("Warp", False),
        ("Unknown", False),
    ],
)
def test_effective_policy_does_not_override_managed_settings(monkeypatch, mode, valid):
    run = Mock(return_value=Mock(stdout=f"(network policy) Mode: {mode}\n"))
    monkeypatch.setattr(S, "run", run)
    if valid:
        S.verify_warp_policy()
    else:
        with pytest.raises(S.SetupError, match="Traffic only"):
            S.verify_warp_policy()
    assert run.call_count == 1


@pytest.mark.parametrize("approved", [True, False])
def test_overlap_requires_explicit_continuation(monkeypatch, approved):
    monkeypatch.setattr(
        S,
        "run",
        Mock(
            return_value=Mock(
                stdout=json.dumps([{"dst": "192.168.50.0/24", "dev": "eth0"}])
            )
        ),
    )
    ask = Mock(return_value=approved)
    monkeypatch.setattr(S, "ask", ask)
    if approved:
        S.check_network_overlap("Linux")
    else:
        with pytest.raises(S.SetupError, match="not accepted"):
            S.check_network_overlap("Linux")
    ask.assert_called_once()


def test_route_parsing_excludes_default_and_linux_warp_routes():
    routes = [
        {"dst": "default"},
        {"dst": "0.0.0.0/0"},
        {"dst": "192.168.50.250/32", "dev": "CloudflareWARP"},
        {"dst": "10.0.0.0/8"},
        {"dst": "192.168.50.0/24", "dev": "tun0"},
    ]
    assert S.overlapping_routes(json.dumps(routes)) == ["192.168.50.0/24"]
    assert S.overlapping_routes(
        "default 192.168.1.1 UGSc en0\n192.168.50 link#4 UCS en0\n192.168.50.250 10.0.0.1 UGH utun4\n",
        macos=True,
    ) == ["192.168.50.0/24", "192.168.50.250/32"]


@pytest.mark.parametrize("dns_ok", [True, False])
def test_migration_requires_independent_dns_before_removal(
    tmp_path, monkeypatch, dns_ok
):
    hosts = tmp_path / "hosts"
    hosts.write_text(S.HOSTS_ENTRY + "\n")
    monkeypatch.setattr(S, "HOSTS", hosts)
    monkeypatch.setattr(
        S,
        "dns_addresses",
        Mock(return_value={S.ENDPOINT_IP})
        if dns_ok
        else Mock(side_effect=S.SetupError("DNS rejected")),
    )
    monkeypatch.setattr(
        S.socket,
        "getaddrinfo",
        Mock(return_value=[(2, 1, 6, "", (S.ENDPOINT_IP, 443))]),
    )
    remove = Mock()
    monkeypatch.setattr(S, "remove_hostname", remove)
    if dns_ok:
        S.configure_hostname()
        remove.assert_called_once()
    else:
        with pytest.raises(S.SetupError, match="DNS rejected"):
            S.configure_hostname()
        remove.assert_not_called()


def test_route_inspection_failure_does_not_silently_pass(monkeypatch):
    monkeypatch.setattr(S, "run", Mock(return_value=Mock(stdout="invalid json")))
    with pytest.raises(S.SetupError, match="Cannot inspect"):
        S.check_network_overlap("Linux")


def test_wrong_policy_prevents_connect(monkeypatch):
    monkeypatch.setattr(
        S, "warp_json", Mock(return_value={"organization": "dphispace"})
    )
    monkeypatch.setattr(S, "wsl_bridge", Mock(return_value=Mock()))
    run = Mock(
        return_value=Mock(stdout="(network policy) Mode: WarpWithDnsOverHttps\n")
    )
    monkeypatch.setattr(S, "run", run)
    with pytest.raises(S.SetupError, match="Traffic only"):
        S.enroll()
    assert all("connect" not in call.args[0] for call in run.call_args_list)


@pytest.mark.parametrize(
    "release,package", [({"ID": "ubuntu"}, "dnsutils"), ({"ID": "arch"}, "bind")]
)
def test_missing_dns_tool_installation_is_approved(monkeypatch, release, package):
    monkeypatch.setattr(S.shutil, "which", Mock(side_effect=[None, "/usr/bin/dig"]))
    ask, run = Mock(return_value=True), Mock()
    monkeypatch.setattr(S, "ask", ask)
    monkeypatch.setattr(S, "run", run)
    S.ensure_dns_tools("Linux", release)
    ask.assert_called_once()
    assert any(package in call.args[0] for call in run.call_args_list)


def test_missing_dns_tool_decline_makes_no_changes(monkeypatch):
    monkeypatch.setattr(S.shutil, "which", Mock(return_value=None))
    monkeypatch.setattr(S, "ask", Mock(return_value=False))
    run = Mock()
    monkeypatch.setattr(S, "run", run)
    with pytest.raises(S.SetupError, match="declined"):
        S.ensure_dns_tools("Linux", {"ID": "ubuntu"})
    run.assert_not_called()


def test_legacy_hosts_cleanup_survives_hostname_change():
    original = "127.0.0.1 localhost\n" + S.LEGACY_HOSTS_ENTRY + "\n"
    assert S.ENDPOINT_HOST == "ground.dphispace.com"
    assert S.hosts_contents(original, "remove") == "127.0.0.1 localhost\n"
    edited = original.replace(S.LEGACY_HOSTS_ENTRY, S.LEGACY_HOSTS_ENTRY + " edited")
    assert S.hosts_contents(edited, "remove") == edited
