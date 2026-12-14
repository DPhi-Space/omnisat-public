import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import httpx
import pytest

from omnicloud_cli import command_line as cli
from omnicloud_cli import run_log_follow
from omnicloud_cli.gsm_connection import GSMRequestInterrupted


def line(second, text, component="payload"):
    return {
        "timestamp": f"2026-12-11T12:00:{second:02d}.000000Z",
        "componentName": component,
        "line": text,
    }


def page(*lines, cursor=None):
    return {"logs": list(lines), **({"nextCursor": cursor} if cursor else {})}


def client(phases, pages):
    return SimpleNamespace(
        get_run=AsyncMock(side_effect=[{"phase": value} for value in phases]),
        get_logs=AsyncMock(side_effect=pages),
    )


def records(capsys):
    return [json.loads(row) for row in capsys.readouterr().out.splitlines()]


@pytest.fixture(autouse=True)
def no_poll_delay(monkeypatch):
    monkeypatch.setattr(run_log_follow, "POLL_INTERVAL", 0)


def test_follow_is_foreground_and_excludes_manual_cursor():
    parser = cli._parser()
    legacy = parser.parse_args(["run", "logs", "run-1", "--cursor", "original"])
    assert not legacy.follow
    assert legacy.cursor == "original"
    args = parser.parse_args(
        ["run", "logs", "run-1", "--follow", "--component-name", "payload", "--json"]
    )
    assert args.follow and args.json and args.component_name == "payload"
    with pytest.raises(SystemExit):
        parser.parse_args(["run", "logs", "run-1", "--cursor", "original", "--follow"])
    with pytest.raises(SystemExit):
        cli._command_parser().parse_args(["run", "logs", "run-1", "--follow"])


async def test_follow_catches_up_across_pages_and_preserves_identical_records(capsys):
    before, repeat, new, final = (
        line(0, "start"),
        line(1, "repeat"),
        line(2, "next"),
        line(3, "done"),
    )
    peer = client(
        ["Running", "Running", "Succeeded"],
        [
            page(before, repeat),
            page(repeat, new, cursor="older"),
            page(before, repeat),
            page(new, final),
        ],
    )
    begin_poll = Mock()
    await run_log_follow.follow_run_logs(
        peer,
        run_id="run-1",
        component="payload",
        limit=2,
        as_json=True,
        begin_poll=begin_poll,
    )
    output = records(capsys)
    assert [row["line"] for row in output if row["type"] == "log"] == [
        "start",
        "repeat",
        "repeat",
        "next",
        "done",
    ]
    assert not any(row["type"] == "gap" for row in output)
    assert output[0] == {"type": "status", "state": "connected"}
    assert output[-1] == {"type": "status", "state": "finished", "phase": "Succeeded"}
    assert peer.get_logs.await_args_list == [
        call("run-1", component_name="payload", limit=2, cursor=cursor)
        for cursor in [None, None, "older", None]
    ]
    assert begin_poll.call_count == 3


async def test_initial_page_does_not_replay_older_identical_timestamps(capsys):
    same = line(1, "same")
    update = line(2, "new")
    peer = client(
        ["Running", "Succeeded"],
        [
            page(same, cursor="initial-older"),
            page(same),
            page(update, cursor="final-older"),
            page(same, cursor="tie"),
            page(same),
        ],
    )
    await run_log_follow.follow_run_logs(
        peer,
        run_id="run-1",
        component=None,
        limit=1,
        as_json=True,
        begin_poll=lambda: None,
    )
    output = records(capsys)
    assert [row["line"] for row in output if row["type"] == "log"] == ["same", "new"]
    assert not any(row["type"] == "gap" for row in output)


async def test_follow_signals_gap_after_at_most_three_pages(capsys):
    peer = client(
        ["Running", "Succeeded"],
        [
            page(line(0, "initial")),
            page(line(5, "five"), cursor="older"),
            page(line(4, "four"), cursor="older-still"),
            page(line(3, "three"), cursor="outside-budget"),
        ],
    )
    await run_log_follow.follow_run_logs(
        peer,
        run_id="run-1",
        component=None,
        limit=1,
        as_json=True,
        begin_poll=lambda: None,
    )
    output = records(capsys)
    assert [row["type"] for row in output] == [
        "status",
        "log",
        "gap",
        "log",
        "log",
        "log",
        "status",
    ]
    assert [row["line"] for row in output if row["type"] == "log"] == [
        "initial",
        "three",
        "four",
        "five",
    ]
    assert peer.get_logs.await_count == 4


async def test_transient_failure_keeps_boundary_and_retries_final_fetch(capsys):
    first, final = line(1, "first"), line(2, "last")
    peer = client(
        ["Running", "Canceled"],
        [
            page(first),
            GSMRequestInterrupted("contact unavailable"),
            httpx.HTTPStatusError(
                "temporary failure",
                request=httpx.Request("GET", "https://ground.example"),
                response=httpx.Response(503),
            ),
            page(first, final),
        ],
    )
    await run_log_follow.follow_run_logs(
        peer,
        run_id="run-1",
        component=None,
        limit=None,
        as_json=True,
        begin_poll=lambda: None,
    )
    output = records(capsys)
    assert [row["state"] for row in output if row["type"] == "status"] == [
        "connected",
        "reconnecting",
        "connected",
        "finished",
    ]
    assert [row["line"] for row in output if row["type"] == "log"] == ["first", "last"]
    assert peer.get_run.await_count == 2


@pytest.mark.parametrize("status", [401, 403, 404])
async def test_permissions_or_missing_run_fail_without_retry(status, capsys):
    error = httpx.HTTPStatusError(
        "permanent",
        request=httpx.Request("GET", "https://ground.example"),
        response=httpx.Response(status),
    )
    peer = SimpleNamespace(get_run=AsyncMock(side_effect=error), get_logs=AsyncMock())
    with pytest.raises(httpx.HTTPStatusError):
        await run_log_follow.follow_run_logs(
            peer,
            run_id="run-1",
            component=None,
            limit=None,
            as_json=True,
            begin_poll=lambda: None,
        )
    assert peer.get_run.await_count == 1
    peer.get_logs.assert_not_awaited()
    assert capsys.readouterr().out == ""


async def test_cancellation_stops_inflight_read():
    listening = asyncio.Event()

    async def wait_for_logs(*_args, **_kwargs):
        listening.set()
        await asyncio.Event().wait()

    peer = SimpleNamespace(
        get_run=AsyncMock(return_value={"phase": "Running"}),
        get_logs=AsyncMock(side_effect=wait_for_logs),
    )
    task = asyncio.create_task(
        run_log_follow.follow_run_logs(
            peer,
            run_id="run-1",
            component=None,
            limit=None,
            as_json=True,
            begin_poll=lambda: None,
        )
    )
    await asyncio.wait_for(listening.wait(), timeout=2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    peer.get_logs.assert_awaited_once()


async def test_actual_command_routes_to_follower_and_keeps_terminal_output_safe(
    monkeypatch, capsys
):
    peer = client(["Failed"], [page(line(1, "\x1b[2Jprogram output"))])
    captured = {}

    @asynccontextmanager
    async def session(*_args, **kwargs):
        captured.update(kwargs)
        yield peer, None

    monkeypatch.setattr(cli, "_session", session)
    args = cli._parser().parse_args(
        ["--spacecraft", "thor-devkit-stable", "run", "logs", "run-1", "--follow"]
    )
    args.gsm_url = cli._SPACECRAFT_ENDPOINTS["thor-devkit-stable"]
    args.mode = "real"
    args.username = args.tenant = None
    args.request_timeout = 120
    assert await cli._run(args) == 0
    assert captured["connection_timeout"] == 5
    assert captured["mode"] == "real"
    output = capsys.readouterr()
    assert "program output" in output.out and "\x1b" not in output.out
    assert "Run finished: Failed." in output.err


async def test_empty_initial_page_follows_all_available_new_pages(capsys):
    peer = client(
        ["Running", "Succeeded"],
        [
            page(),
            page(line(4, "four"), cursor="third"),
            page(line(3, "three"), cursor="second"),
            page(line(2, "two"), cursor="first"),
        ],
    )
    await run_log_follow.follow_run_logs(
        peer,
        run_id="run-1",
        component=None,
        limit=1,
        as_json=True,
        begin_poll=lambda: None,
    )
    output = records(capsys)
    assert [row["type"] for row in output] == [
        "status",
        "gap",
        "log",
        "log",
        "log",
        "status",
    ]
    assert [row["line"] for row in output if row["type"] == "log"] == [
        "two",
        "three",
        "four",
    ]
