import json
import sys
from unittest.mock import AsyncMock, Mock

import pytest

from omnicloud_cli import command_line

DEVKIT_DASHBOARD = "https://ground-devkit-01.public.dphispace.com/grafana/devkit-01/d/ground-overview/satellite-overview"


@pytest.mark.parametrize(
    ("target", "url"),
    [
        ([], "https://ground.public.dphispace.com/grafana/"),
        (
            ["--spacecraft", "thor-devkit-stable"],
            "https://ground.public.dphispace.com/grafana/",
        ),
        (
            ["--endpoint", command_line.GROUND],
            "https://ground.public.dphispace.com/grafana/",
        ),
        (["--spacecraft", "thor-devkit-01"], DEVKIT_DASHBOARD),
    ],
)
def test_dashboard_opens_in_one_shot_without_service_session(
    monkeypatch, tmp_path, target, url
):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["omnicloud-cli", *target, "--json", "dashboard"])
    browser = Mock(return_value=True)
    session = Mock(side_effect=AssertionError("dashboard must launch locally"))
    monkeypatch.setattr(command_line.webbrowser, "open_new_tab", browser)
    monkeypatch.setattr(command_line, "_run_session", session)

    command_line.main()

    browser.assert_called_once_with(url)
    session.assert_not_called()


@pytest.mark.parametrize(
    ("config", "browser_available", "message"),
    [
        ({}, False, "https://ground.public.dphispace.com/grafana/"),
        ({}, OSError(), "https://ground.public.dphispace.com/grafana/"),
        (
            {"endpoint": "https://ground-devkit-01.public.dphispace.com"},
            False,
            DEVKIT_DASHBOARD,
        ),
    ],
)
def test_dashboard_failure(
    monkeypatch, tmp_path, capsys, config, browser_available, message
):
    config_file = tmp_path / "config.json"
    config_file.write_text(json.dumps(config))
    monkeypatch.setattr(
        sys, "argv", ["omnicloud-cli", "--config", str(config_file), "dashboard"]
    )
    browser = Mock(return_value=browser_available)
    if isinstance(browser_available, OSError):
        browser.side_effect = browser_available
    monkeypatch.setattr(command_line.webbrowser, "open_new_tab", browser)

    with pytest.raises(SystemExit) as error:
        command_line.main()

    assert error.value.code == 1
    assert message in capsys.readouterr().err
    browser.assert_called_once_with(message)


def test_unknown_dashboard_never_opens_stable(monkeypatch):
    browser = Mock()
    monkeypatch.setattr(command_line.webbrowser, "open_new_tab", browser)
    with pytest.raises(ValueError, match="No dashboard is configured"):
        command_line._open_dashboard("https://unknown.example")
    browser.assert_not_called()


async def test_inline_dashboard_uses_selected_endpoint(monkeypatch):
    browser = Mock(return_value=True)
    monkeypatch.setattr(command_line.webbrowser, "open_new_tab", browser)
    session = Mock(prompt_async=AsyncMock(side_effect=["dashboard", "quit"]))
    monkeypatch.setattr(command_line, "PromptSession", Mock(return_value=session))
    status = Mock(url="https://ground-devkit-01.public.dphispace.com", mode="dev")
    await command_line._prompt(object(), gsm_status=status)
    browser.assert_called_once_with(DEVKIT_DASHBOARD)


@pytest.mark.parametrize("opened", [True, False])
def test_docs_opens_without_service_session(monkeypatch, tmp_path, capsys, opened):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(
        sys,
        "argv",
        ["omnicloud-cli", "--spacecraft", "thor-devkit-01", "--dev", "docs"],
    )
    browser = Mock(return_value=opened)
    session = Mock(side_effect=AssertionError("docs must launch locally"))
    monkeypatch.setattr(command_line.webbrowser, "open_new_tab", browser)
    monkeypatch.setattr(command_line, "_run_session", session)

    if opened:
        command_line.main()
    else:
        with pytest.raises(SystemExit) as error:
            command_line.main()
        assert error.value.code == 1
        assert "https://omnisat.dphispace.com/docs" in capsys.readouterr().err

    browser.assert_called_once_with("https://omnisat.dphispace.com/docs")
    session.assert_not_called()


@pytest.mark.parametrize(
    ("prefix", "command"), [("dash", "dashboard"), ("doc", "docs")]
)
def test_browser_command_help_and_completion(prefix, command):
    assert command in command_line._parser().format_help()
    assert command_line._completion_candidates(prefix, prefix, set(), set()) == [
        command
    ]


@pytest.mark.parametrize("endpoint_key", ["endpoint", "gsm_url"])
def test_config_and_explicit_precedence(tmp_path, monkeypatch, capsys, endpoint_key):
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(
            {
                "username": "alice",
                "tenant": "team",
                endpoint_key: command_line.GROUND,
                "mode": "real",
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
            "--json",
            "workload",
            "list",
        ],
    )
    command_line.main()
    assert (seen[0].username, seen[0].tenant, seen[0].mode) == (None, None, "dev")
    assert seen[0].gsm_url == command_line.GROUND and seen[0].connection_timeout == 4


def test_command_without_credentials_reaches_sign_in(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["omnicloud-cli", "workload", "list"])

    async def run(args):
        assert (args.username, args.tenant, args.gsm_url) == (
            None,
            None,
            command_line.GROUND,
        )
        return 0

    monkeypatch.setattr(command_line, "_run", run)
    command_line.main()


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
        monkeypatch.setattr(sys, "argv", ["omnicloud-cli", *options])
        command_line.main()
    assert seen == ["continue", "fail"]
    with pytest.raises(SystemExit):
        command_line._parser().parse_args(["--error-policy", "stop"])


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
        monkeypatch.setattr(
            sys, "argv", ["omnicloud-cli", "--config", str(config), *extra]
        )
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


def test_legacy_config_mode_requires_upgrade(tmp_path, monkeypatch, capsys):
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"mode": "realistic"}))
    monkeypatch.setattr(sys, "argv", ["omnicloud-cli", "--config", str(config)])
    with pytest.raises(SystemExit):
        command_line.main()
    assert (
        "Update the configuration mode from realistic to real."
        in capsys.readouterr().err
    )


def test_trusted_selection_is_local_to_one_invocation(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    path = tmp_path / "profiles.json"
    endpoint = "https://ground-example.public.dphispace.com"
    path.write_text(
        json.dumps(
            {"example": {"endpoint": endpoint, "dashboard_path": "/grafana/example/"}}
        )
    )
    options = ["--trusted-profiles", str(path), "--spacecraft", "example"]
    browser = Mock(return_value=True)
    monkeypatch.setattr(command_line.webbrowser, "open_new_tab", browser)
    monkeypatch.setattr(sys, "argv", ["cli", *options, "dashboard"])
    command_line.main()
    browser.assert_called_once_with(endpoint + "/grafana/example/")
    run = AsyncMock(return_value=0)
    monkeypatch.setattr(command_line, "_run", run)
    monkeypatch.setattr(sys, "argv", ["cli", *options, "workload", "list"])
    command_line.main()
    selected = run.await_args.args[0]
    assert (selected.gsm_url, selected.spacecraft, selected.mode) == (
        endpoint,
        "example",
        "real",
    )
    for extra in (
        options[:2],
        options[2:],
        ["--endpoint", endpoint],
        ["--trusted-profiles", str(path), "--spacecraft", "other"],
    ):
        monkeypatch.setattr(sys, "argv", ["cli", *extra, "workload", "list"])
        with pytest.raises(SystemExit):
            command_line.main()
    run.assert_awaited_once()


@pytest.mark.parametrize(
    "bad",
    [
        {"endpoint": "https://arbitrary.invalid"},
        {"endpoint": "http://ground-example.public.dphispace.com"},
        {"endpoint": "https://ground-example.public.dphispace.com.evil.test"},
        {"endpoint": "https://ground-example.public.dphispace.com@evil.test"},
        {"endpoint": "https://ground-devkit-01.public.dphispace.com"},
        {"dashboard_path": "//other.test/grafana/"},
        {"dashboard_path": "/grafana/../login"},
        {"dashboard_path": "/grafana/%2f"},
        {"issuer": "https://login.invalid"},
    ],
)
def test_invalid_trusted_target_never_authenticates(monkeypatch, tmp_path, bad):
    path = tmp_path / "profiles.json"
    profile = {
        "endpoint": "https://ground-example.public.dphispace.com",
        "dashboard_path": "/grafana/",
    } | bad
    path.write_text(json.dumps({"example": profile}))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "cli",
            "--spacecraft",
            "example",
            "--trusted-profiles",
            str(path),
            "workload",
            "list",
        ],
    )
    run = AsyncMock()
    monkeypatch.setattr(command_line, "_run", run)
    with pytest.raises(SystemExit):
        command_line.main()
    run.assert_not_called()
