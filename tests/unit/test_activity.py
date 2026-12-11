"""Activity is an offline, best-effort view of local CLI outcomes."""

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from omnicloud_cli import activity
from omnicloud_cli import command_line as cli


def command(name="run"):
    return SimpleNamespace(command=name, content="secret-argument")


def finish_writing(recorder):
    recorder.close()
    if recorder._worker is not None:
        recorder._worker.join(3)
        assert not recorder._worker.is_alive()


async def wait_for_rows(path, predicate):
    async with asyncio.timeout(4):
        while True:
            try:
                rows = activity.list_activity("thor-devkit-stable", path=path)
            except RuntimeError:
                # The writer may have created the file and be initializing its schema.
                rows = []
            match = next((row for row in rows if predicate(row)), None)
            if match is not None:
                return match
            await asyncio.sleep(0.01)


def test_cli_lists_offline_and_filters_selected_spacecraft(
    monkeypatch, tmp_path, capsys
):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    for spacecraft, mode in [("thor-devkit-stable", "real"), ("thor-devkit-01", "dev")]:
        recorder = activity.ActivityRecorder(spacecraft)
        operation = recorder.start(command(), mode=mode, source="one_shot")
        operation.observe(
            "completed", result={"runId": f"run-{mode}", "logs": "secret-log"}
        )
        finish_writing(recorder)

    def invoke(*args):
        monkeypatch.setattr(sys, "argv", ["omnicloud-cli", *args])
        cli.main()
        return capsys.readouterr().out

    table = invoke("activity", "list")
    assert "run-real" in table and "run-dev" not in table
    result = json.loads(
        invoke("--json", "--spacecraft", "thor-devkit-01", "activity", "list")
    )
    assert result["version"] == 1
    assert [(row["run_id"], row["mode"]) for row in result["operations"]] == [
        ("run-dev", "dev")
    ]
    result = json.loads(invoke("--json", "activity", "list", "--all-spacecraft"))
    assert {row["run_id"] for row in result["operations"]} == {"run-dev", "run-real"}
    path = activity._path()
    assert b"secret" not in path.read_bytes()
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600
        assert path.parent.stat().st_mode & 0o777 == 0o700


def test_empty_history_creates_no_file(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["omnicloud-cli", "--json", "activity", "list"])
    cli.main()
    assert json.loads(capsys.readouterr().out) == {"version": 1, "operations": []}
    assert not activity._path().exists()


@pytest.mark.parametrize("opt_out", [False, True])
def test_one_shot_records_command_outcome_before_rendering(
    monkeypatch, tmp_path, opt_out
):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    argv = ["omnicloud-cli", "--dev", "--json"]
    if opt_out:
        argv.append("--no-activity")
    monkeypatch.setattr(sys, "argv", [*argv, "run", "get", "run-1"])

    @asynccontextmanager
    async def session(*_args, **_kwargs):
        yield SimpleNamespace(access_token="secret-token"), None

    async def execute(_client, _args, **_kwargs):
        # Reading a failed Run is a successful local operation.
        return {"runId": "run-1", "phase": "Failed", "logs": "secret-log"}

    monkeypatch.setattr(cli, "_session", session)
    monkeypatch.setattr(cli, "_execute", execute)
    monkeypatch.setattr(cli, "_remember_run_ids", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(cli, "_render", lambda *_args, **_kwargs: None)
    cli.main()

    rows = activity.list_activity("thor-devkit-stable")
    if opt_out:
        assert rows == []
        assert not activity._path().exists()
    else:
        assert len(rows) == 1
        row = rows[0]
        assert row["operation"] == "run get"
        assert row["source"] == "one_shot"
        assert row["state"] == "completed"
        assert row["run_id"] == "run-1"
        assert row["started_at"] <= row["finished_at"]
        assert b"secret" not in activity._path().read_bytes()


async def test_killed_session_preserves_its_last_wait_state(tmp_path, monkeypatch):
    path = tmp_path / "activity" / "history.sqlite3"
    script = """
import sys
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from omnicloud_cli.activity import ActivityRecorder
recorder = ActivityRecorder("thor-devkit-stable", Path(sys.argv[1]))
operation = recorder.start(SimpleNamespace(command="run"), mode="real", source="interactive")
operation.observe("waiting_for_contact")
Event().wait()
"""
    child = subprocess.Popen([sys.executable, "-c", script, str(path)])
    other = activity.ActivityRecorder("thor-devkit-stable", path)
    try:
        operation = other.start(command(), mode="dev", source="one_shot")
        operation.observe("completed", result={"run": {"runId": "run-2"}})
        finish_writing(other)
        waiting = await wait_for_rows(
            path, lambda row: row["state"] == "waiting_for_contact"
        )
        assert waiting["session_ended"] is False
        assert len(activity.list_activity("thor-devkit-stable", path=path)) == 2
    finally:
        child.kill()
        child.wait(timeout=5)
    future = activity.time.time() + activity.SESSION_LEASE_SECONDS + 1
    monkeypatch.setattr(activity, "time", SimpleNamespace(time=lambda: future))
    rows = activity.list_activity("thor-devkit-stable", path=path)
    waiting = next(row for row in rows if row["id"] == waiting["id"])
    assert waiting["session_ended"] is True
    assert waiting["state"] == "waiting_for_contact"
    assert waiting["finished_at"] is None


async def test_retention_is_global_and_keeps_live_entries(tmp_path, monkeypatch):
    path = tmp_path / "activity" / "history.sqlite3"
    clock = SimpleNamespace(now=100_000)
    monkeypatch.setattr(activity, "time", SimpleNamespace(time=lambda: clock.now))
    monkeypatch.setattr(activity, "RECENT_LIMIT", 2)

    old = activity.ActivityRecorder("thor-devkit-stable", path)
    old.start(command(), mode="real", source="one_shot").observe(
        "completed", result={"runId": "old"}
    )
    finish_writing(old)

    clock.now += activity.RETENTION_SECONDS + 1
    recorder = activity.ActivityRecorder("thor-devkit-stable", path)
    try:
        recorder.start(command(), mode="real", source="interactive")
        for n in range(3):
            clock.now += 1
            recorder.start(command(), mode="real", source="one_shot").observe(
                "completed", result={"runId": f"new-{n}"}
            )
        await wait_for_rows(path, lambda row: row["run_id"] == "new-2")
        rows = activity.list_activity("thor-devkit-stable", path=path)
        assert [row["run_id"] for row in rows] == [None, "new-2", "new-1"]
        with sqlite3.connect(path) as db:
            assert db.execute("SELECT COUNT(*) FROM operations").fetchone() == (3,)
    finally:
        finish_writing(recorder)


def test_unavailable_activity_store_preserves_command_execution(
    monkeypatch, tmp_path, capsys
):
    broken = tmp_path / "state"
    broken.touch()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(broken))
    monkeypatch.setattr(
        sys, "argv", ["omnicloud-cli", "--json", "--dev", "run", "get", "r"]
    )

    @asynccontextmanager
    async def session(*_args, **_kwargs):
        yield SimpleNamespace(access_token=None), None

    async def execute(*_args, **_kwargs):
        return {"runId": "r", "phase": "Running"}

    monkeypatch.setattr(cli, "_session", session)
    monkeypatch.setattr(cli, "_execute", execute)
    monkeypatch.setattr(cli, "_remember_run_ids", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(cli.import_completion, "remember", lambda *_args: None)
    cli.main()
    assert json.loads(capsys.readouterr().out) == {"runId": "r", "phase": "Running"}
