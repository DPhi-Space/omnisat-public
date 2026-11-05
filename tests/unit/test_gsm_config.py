import json
import sys

import pytest

from omnicloud_cli import command_line


@pytest.mark.parametrize("endpoint_key", ["endpoint", "gsm_url"])
def test_config_and_explicit_precedence(tmp_path, monkeypatch, capsys, endpoint_key):
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(
            {
                "username": "alice",
                "tenant": "team",
                endpoint_key: "http://gsm",
                "mode": "realistic",
                "connection_timeout": 4,
            }
        )
    )
    seen = []

    async def run(args):
        seen.append(args)
        return 0

    monkeypatch.setattr(command_line, "_run", run)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "omnicloud-cli",
            "--config",
            str(config),
            "--dev",
            "--username",
            "bob",
            "--json",
            "workload",
            "list",
        ],
    )
    command_line.main()
    assert (seen[0].username, seen[0].tenant, seen[0].mode) == ("bob", "team", "dev")
    assert seen[0].gsm_url == "http://gsm" and seen[0].connection_timeout == 4


def test_missing_credentials_fail_clearly(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["omnicloud-cli", "workload", "list"])
    with pytest.raises(SystemExit):
        command_line.main()
    assert "Username and tenant are required" in capsys.readouterr().err


@pytest.mark.parametrize("value", ["stop", "", None, 1])
def test_invalid_config_error_policy_rejected(value, tmp_path, monkeypatch, capsys):
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps({"username": "alice", "tenant": "team", "error_policy": value})
    )
    monkeypatch.setattr(sys, "argv", ["omnicloud-cli", "--config", str(config)])
    with pytest.raises(SystemExit):
        command_line.main()
    assert "error_policy" in capsys.readouterr().err


def test_default_and_explicit_error_policy(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    seen = []

    async def run(args):
        seen.append(args.error_policy)
        return 0

    monkeypatch.setattr(command_line, "_run", run)
    for options in ([], ["--error-policy", "fail"]):
        monkeypatch.setattr(sys, "argv", ["omnicloud-cli", "alice", "team", *options])
        command_line.main()
    assert seen == ["continue", "fail"]
    with pytest.raises(SystemExit):
        command_line._parser().parse_args(["alice", "team", "--error-policy", "stop"])


@pytest.mark.parametrize("configured", ["right"])
def test_layout_config_precedence(configured, tmp_path, monkeypatch):
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps({"username": "alice", "tenant": "team", "layout": configured})
    )
    seen = []

    async def run(args):
        seen.append(args.layout)
        return 0

    monkeypatch.setattr(command_line, "_run", run)
    for extra in ([], ["--layout", "right"]):
        monkeypatch.setattr(sys, "argv", ["omnicloud-cli", "--config", str(config), *extra])
        command_line.main()
    assert seen == [configured, "right"]


@pytest.mark.parametrize("value", [None, "", "wide", "auto", "bottom", "inline", 1, []])
def test_invalid_layout_config_rejected(value, tmp_path, monkeypatch, capsys):
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps({"username": "alice", "tenant": "team", "layout": value})
    )
    monkeypatch.setattr(sys, "argv", ["omnicloud-cli", "--config", str(config)])
    with pytest.raises(SystemExit):
        command_line.main()
    assert "layout" in capsys.readouterr().err
