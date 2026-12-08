import subprocess
from unittest.mock import Mock

import pytest

from omnicloud_cli import command_line, upstream_notice


@pytest.mark.parametrize(
    "result", ["different", "same", "offline", "timeout", "missing"]
)
def test_notice(tmp_path, monkeypatch, capsys, result):
    monkeypatch.setattr(upstream_notice, "__file__", str(tmp_path / "src/pkg/check.py"))
    (tmp_path / "pyproject.toml").touch()
    (tmp_path / ".git").touch()
    local = "a" * 40
    remote = local if result == "same" else "b" * 40
    outcome = {
        "offline": subprocess.CalledProcessError(1, "git"),
        "timeout": subprocess.TimeoutExpired("git", 3),
        "missing": FileNotFoundError("git"),
    }.get(result, Mock(stdout=f"{remote}\trefs/heads/main\n"))
    git = Mock(side_effect=[Mock(stdout=local), outcome])
    monkeypatch.setattr(upstream_notice.subprocess, "run", git)

    acknowledge = Mock(return_value="")
    monkeypatch.setattr("builtins.input", acknowledge)
    upstream_notice.show_upstream_notice()

    assert acknowledge.call_count == (1 if result == "different" else 0)
    assert git.call_args.args[0][-3:] == [
        "--exit-code",
        upstream_notice._OFFICIAL_REPO,
        "refs/heads/main",
    ]
    assert git.call_args.kwargs["timeout"] == 3
    assert capsys.readouterr().err == (
        f"\n[WARNING] Official OmniCloud main is at {remote[:7]}. This checkout is at {local[:7]}.\n\nPress Enter to continue.\n"
        if result == "different"
        else ""
    )


def test_no_checkout(tmp_path, monkeypatch):
    monkeypatch.setattr(upstream_notice, "__file__", str(tmp_path / "src/pkg/check.py"))
    git = Mock()
    monkeypatch.setattr(upstream_notice.subprocess, "run", git)
    upstream_notice.show_upstream_notice()
    git.assert_not_called()


@pytest.mark.parametrize(
    "args,tty,completion,expected",
    [
        ([], True, False, ["notice", "run"]),
        (["--json"], True, False, ["run"]),
        (["logout"], True, False, ["run"]),
        ([], False, False, ["run"]),
        ([], True, True, ["run"]),
        (["--help"], True, False, []),
    ],
)
def test_startup_gate(monkeypatch, tmp_path, args, tty, completion, expected):
    calls = []

    async def run(_):
        calls.append("run")
        return 0

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(command_line.argcomplete, "autocomplete", lambda _: None)
    monkeypatch.setattr(command_line.sys, "argv", ["omnicloud-cli", *args])
    monkeypatch.setattr(command_line.sys.stdin, "isatty", lambda: tty)
    monkeypatch.setattr(command_line.sys.stdout, "isatty", lambda: tty)
    monkeypatch.delenv("_ARGCOMPLETE", raising=False)
    if completion:
        monkeypatch.setenv("_ARGCOMPLETE", "1")
    monkeypatch.setattr(command_line, "_run", run)
    monkeypatch.setattr(
        command_line, "show_upstream_notice", lambda: calls.append("notice")
    )
    if "--help" in args:
        with pytest.raises(SystemExit) as exit_info:
            command_line.main()
        assert exit_info.value.code == 0
    else:
        command_line.main()
    assert calls == expected


def test_notice_preserves_dirty_detached_fork(tmp_path, monkeypatch, capsys):
    def git(*args):
        return subprocess.check_output(
            ["git", "-C", str(tmp_path), *args], text=True
        ).strip()

    git("init", "-q")
    (tmp_path / "pyproject.toml").touch()
    git("add", "pyproject.toml")
    git(
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.com",
        "commit",
        "-qm",
        "Local commit",
    )
    git("switch", "--detach", "-q")
    git("remote", "add", "origin", "https://example.invalid/fork.git")
    (tmp_path / "pyproject.toml").write_text("# local changes\n")
    before = git("rev-parse", "HEAD"), git("show-ref"), git("status", "--porcelain")
    run = subprocess.run

    def intercept(args, **kwargs):
        if "ls-remote" in args:
            assert upstream_notice._OFFICIAL_REPO in args
            return Mock(stdout=f"{'b' * 40}\trefs/heads/main\n")
        return run(args, **kwargs)

    monkeypatch.setattr(upstream_notice, "__file__", str(tmp_path / "src/pkg/check.py"))
    monkeypatch.setattr(upstream_notice.subprocess, "run", intercept)
    monkeypatch.setattr("builtins.input", lambda: "")
    upstream_notice.show_upstream_notice()
    assert before == (
        git("rev-parse", "HEAD"),
        git("show-ref"),
        git("status", "--porcelain"),
    )
    assert (tmp_path / "pyproject.toml").read_text() == "# local changes\n"
    assert before[0][:7] in capsys.readouterr().err
