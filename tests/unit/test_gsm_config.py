import json
import sys

import pytest

from omnicloud_cli import command_line


def test_config_and_explicit_precedence(tmp_path, monkeypatch, capsys):
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(
            {
                "username": "alice",
                "tenant": "team",
                "gsm_url": "http://gsm",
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
            "cc-cli",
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
    monkeypatch.setattr(sys, "argv", ["cc-cli", "workload", "list"])
    with pytest.raises(SystemExit):
        command_line.main()
    assert "Username and tenant are required" in capsys.readouterr().err
