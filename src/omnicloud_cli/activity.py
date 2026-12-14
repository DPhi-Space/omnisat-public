"""Best-effort, workstation-local summaries of customer CLI operations."""

import json
import os
import re
import sqlite3
import stat
import time
from collections import OrderedDict
from dataclasses import astuple, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from threading import Condition, Thread
from uuid import uuid4

from rich.table import Table

RETENTION_SECONDS = 24 * 60 * 60
RECENT_LIMIT = 200
HEARTBEAT_SECONDS = 5
SESSION_LEASE_SECONDS = 20
_WRITE_BUFFER = 512
_CLOSE_BUDGET_SECONDS = 0.1
_TERMINAL = {"completed", "failed", "canceled", "unknown"}

_OPERATIONS = {
    "list": "workload list",
    "get": "workload get",
    "create": "workload create",
    "update": "workload update",
    "delete-definition": "workload delete",
    "start": "workload start",
    "runs": "run list",
    "history": "run history",
    "run": "run create",
    "inspect": "run get",
    "logs": "run logs",
    "cancel": "run cancel",
    "exec": "run exec",
    "build": "build create",
    "builds": "build list",
    "build-history": "build history",
    "inspect-build": "build get",
    "build-logs": "build logs",
    "cancel-build": "build cancel",
    "images": "image list",
    "image-import": "image import",
    "billing": "billing",
}
_STORAGE_ACTIONS = {
    "create",
    "get",
    "list",
    "summary",
    "delete",
    "files",
    "uplink",
    "downlink",
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    lease_until REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS operations (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    spacecraft TEXT NOT NULL,
    mode TEXT NOT NULL,
    source TEXT NOT NULL,
    state TEXT NOT NULL,
    submitted_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL,
    updated_at REAL NOT NULL,
    run_id TEXT
);
"""
_UPSERT = """
INSERT INTO operations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (id) DO UPDATE SET
    state = excluded.state,
    started_at = excluded.started_at,
    finished_at = excluded.finished_at,
    updated_at = excluded.updated_at,
    run_id = excluded.run_id
"""
_RETAINED = """
WITH recorded AS (
    SELECT operations.*,
           sessions.lease_until <= :now AS session_ended,
           operations.finished_at IS NULL AND sessions.lease_until > :now AS live
    FROM operations JOIN sessions ON operations.session_id = sessions.id
), recent AS (
    SELECT * FROM recorded
    WHERE NOT live AND updated_at >= :cutoff
    ORDER BY updated_at DESC, id DESC LIMIT :limit
), retained AS (
    SELECT * FROM recorded WHERE live
    UNION ALL SELECT * FROM recent
)
"""


def operation_name(args):
    """Resolve only parser-defined names, never arguments supplied to commands."""
    if args.command == "storage":
        action = getattr(args, "storage_command", None)
        return f"storage {action}" if action in _STORAGE_ACTIONS else None
    if args.command == "wait":
        resource = getattr(args, "resource", None)
        return f"{resource} wait" if resource in {"run", "build"} else None
    return _OPERATIONS.get(args.command)


def _result_run_id(result):
    if not isinstance(result, dict):
        return None
    run = result.get("run")
    candidate = result.get("runId")
    if candidate is None and isinstance(run, dict):
        candidate = run.get("runId")
    if isinstance(candidate, str) and re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", candidate
    ):
        return candidate
    return None


def _path():
    root = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    return root / "omnicloud" / "activity" / "history.sqlite3"


def _retention(now):
    return {"now": now, "cutoff": now - RETENTION_SECONDS, "limit": RECENT_LIMIT}


def _private_store(path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.parent.lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise OSError("Activity directory is not a directory")
    if os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise OSError("Activity directory is not private")
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise OSError("Activity store is not a regular file")
        if os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
            raise OSError("Activity store is not private")
    finally:
        os.close(fd)


@dataclass(frozen=True)
class Summary:
    id: str
    session_id: str
    operation: str
    spacecraft: str
    mode: str
    source: str
    state: str
    submitted_at: float
    started_at: float | None
    finished_at: float | None
    updated_at: float
    run_id: str | None = None


class Operation:
    def __init__(self, recorder, summary):
        self.recorder = recorder
        self.summary = summary

    def observe(self, state, *, result=None):
        summary = self.summary
        run_id = _result_run_id(result) or summary.run_id
        if state == summary.state and run_id == summary.run_id:
            return
        now = time.time()
        started_at = summary.started_at
        if started_at is None and state in {"active", "waiting_for_contact"}:
            started_at = now
        self.summary = replace(
            summary,
            state=state,
            started_at=started_at,
            finished_at=now if state in _TERMINAL else None,
            updated_at=now,
            run_id=run_id,
        )
        self.recorder.publish(self.summary)


class ActivityRecorder:
    """Write coalesced snapshots without doing filesystem I/O on the caller."""

    def __init__(self, spacecraft, path=None):
        self.spacecraft = spacecraft
        self.path = _path() if path is None else path
        self.session_id = uuid4().hex
        self._condition = Condition()
        self._pending = OrderedDict()
        self._active = set()
        self._closed = False
        self._worker = None

    def start(self, args, *, mode, source):
        name = operation_name(args)
        if name is None or mode not in {"dev", "real"}:
            return None
        now = time.time()
        queued = source == "interactive"
        summary = Summary(
            uuid4().hex,
            self.session_id,
            name,
            self.spacecraft,
            mode,
            source,
            "pending" if queued else "active",
            now,
            None if queued else now,
            None,
            now,
        )
        self.publish(summary)
        return Operation(self, summary)

    def publish(self, summary):
        with self._condition:
            if self._closed:
                return
            if summary.finished_at is None:
                self._active.add(summary.id)
            else:
                self._active.discard(summary.id)
            self._pending[summary.id] = summary
            self._pending.move_to_end(summary.id)
            if len(self._pending) > _WRITE_BUFFER:
                self._pending.popitem(last=False)
            if self._worker is None:
                worker = Thread(
                    target=self._write, name="omnicloud-activity", daemon=True
                )
                try:
                    worker.start()
                except RuntimeError:
                    self._closed = True
                    return
                self._worker = worker
            self._condition.notify()

    def close(self):
        with self._condition:
            self._closed = True
            self._condition.notify()
        if self._worker is not None:
            self._worker.join(_CLOSE_BUDGET_SECONDS)

    def _write(self):
        connection = None
        retry = ()
        try:
            while True:
                with self._condition:
                    if not self._pending and not self._closed:
                        timeout = HEARTBEAT_SECONDS if self._active or retry else None
                        self._condition.wait(timeout)
                    pending = {row.id: row for row in retry}
                    pending.update(self._pending)
                    self._pending.clear()
                    closed = self._closed
                rows = tuple(pending.values())[-_WRITE_BUFFER:]
                try:
                    if connection is None:
                        _private_store(self.path)
                        connection = sqlite3.connect(self.path, timeout=0.05)
                        connection.executescript(_SCHEMA)
                    self._save(connection, rows, closed)
                    retry = ()
                except (OSError, sqlite3.Error):
                    if connection is not None:
                        connection.close()
                        connection = None
                    retry = rows
                if closed:
                    return
        finally:
            if connection is not None:
                connection.close()

    def _save(self, connection, rows, closed):
        now = time.time()
        with connection:
            connection.execute(
                "INSERT INTO sessions VALUES (?, ?) "
                "ON CONFLICT (id) DO UPDATE SET lease_until = excluded.lease_until",
                (self.session_id, 0 if closed else now + SESSION_LEASE_SECONDS),
            )
            if rows:
                connection.executemany(_UPSERT, map(astuple, rows))
                connection.execute(
                    _RETAINED
                    + "DELETE FROM operations WHERE id NOT IN (SELECT id FROM retained)",
                    _retention(now),
                )
                connection.execute(
                    "DELETE FROM sessions WHERE lease_until <= ? "
                    "AND id NOT IN (SELECT session_id FROM operations)",
                    (now,),
                )


def list_activity(spacecraft, *, all_spacecraft=False, path=None):
    path = _path() if path is None else path
    if not path.exists():
        return []
    try:
        connection = sqlite3.connect(
            path.absolute().as_uri() + "?mode=ro", uri=True, timeout=0.05
        )
        try:
            connection.row_factory = sqlite3.Row
            data = connection.execute(
                _RETAINED
                + """
                SELECT id, operation, spacecraft, mode, source, state,
                       submitted_at, started_at, finished_at, updated_at, run_id, session_ended
                FROM retained WHERE :all_spacecraft OR spacecraft = :spacecraft
                ORDER BY live DESC, updated_at DESC, id DESC
                """,
                _retention(time.time())
                | {"all_spacecraft": all_spacecraft, "spacecraft": spacecraft},
            )
            records = [dict(row) for row in data]
        finally:
            connection.close()
    except sqlite3.Error as error:
        raise RuntimeError("Local operation history is unavailable.") from error
    for record in records:
        record["session_ended"] = bool(record["session_ended"])
        for field in ("submitted_at", "started_at", "finished_at", "updated_at"):
            if record[field] is not None:
                record[field] = datetime.fromtimestamp(record[field], UTC).isoformat()
    return records


def render_activity(records, *, as_json, console):
    if as_json:
        print(json.dumps({"version": 1, "operations": records}))
        return
    if not records:
        console.print("No local operations recorded.")
        return
    table = Table(
        "Operation", "Spacecraft", "Mode", "State", "Submitted (UTC)", "Run ID"
    )
    for record in records:
        state = record["state"].replace("_", " ")
        if record["session_ended"] and record["finished_at"] is None:
            state += " (session ended)"
        table.add_row(
            record["operation"],
            record["spacecraft"],
            record["mode"].upper(),
            state,
            record["submitted_at"],
            record["run_id"] or "",
        )
    console.print(table)
