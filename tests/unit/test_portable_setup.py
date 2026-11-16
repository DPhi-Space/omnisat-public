"""Portable setup fixtures: no real DNS, sudo or host configuration changes."""

import importlib.util
import socket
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
    original = "127.0.0.1 localhost\n# 1.2.3.4 ground-stable.dphi.space\n"
    updated = S.hosts_contents(original, "add")
    assert updated.count(S.HOSTS_ENTRY) == 1
    assert S.hosts_contents(updated, "add") == updated
    assert S.hosts_contents(updated, "remove") == original
    admin = "192.168.50.250 ground-stable.dphi.space other-name # admin\n"
    assert S.hosts_contents(admin, "add") == admin
    assert S.hosts_contents(admin, "remove") == admin
    edited = updated.replace("192.168.50.250", "192.168.50.251")
    assert S.hosts_contents(edited, "remove") == edited
    with pytest.raises(S.SetupError, match="Conflicting"):
        S.hosts_contents(edited, "add")
    with pytest.raises(S.SetupError, match="Conflicting"):
        S.hosts_contents(updated + "127.0.0.2 ground-stable.dphi.space\n", "add")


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


@pytest.mark.parametrize(
    "resolves,approve", [(True, False), (False, True), (False, False)]
)
def test_resolution_and_explicit_approval(tmp_path, monkeypatch, resolves, approve):
    hosts = tmp_path / "hosts"
    hosts.write_text("127.0.0.1 localhost\n")
    monkeypatch.setattr(S, "HOSTS", hosts)
    resolver = Mock(
        side_effect=[[(2, 1, 6, "", ("192.168.50.250", 443))]]
        if resolves
        else [socket.gaierror(), [(2, 1, 6, "", ("192.168.50.250", 443))]]
    )
    monkeypatch.setattr(S.socket, "getaddrinfo", resolver)
    ask, run = Mock(return_value=approve), Mock()
    monkeypatch.setattr(S, "ask", ask)
    monkeypatch.setattr(S, "run", run)
    if not resolves and not approve:
        with pytest.raises(S.SetupError, match="declined"):
            S.configure_hostname()
        run.assert_not_called()
    else:
        S.configure_hostname()
        assert run.call_count == (0 if resolves else 1)
        if resolves:
            ask.assert_not_called()
        else:
            assert run.call_args.args[0][-2:] == ["--manage-hosts", "add"]


def test_conflict_is_not_silently_replaced(tmp_path, monkeypatch):
    hosts = tmp_path / "hosts"
    original = "127.0.0.2 ground-stable.dphi.space\n"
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
        "192.168.50.250 ground-stable.dphi.space\n",
        S.HOSTS_ENTRY + " edited\n",
    ):
        hosts.write_text(text)
        S.remove_hostname()
    ask.assert_not_called()
    hosts.write_text(S.HOSTS_ENTRY + "\n")
    S.remove_hostname()
    assert run.call_args.args[0][-1] == "remove"
