"""Follow retained Run logs over the existing backward-paginated read API."""

import asyncio
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime

import httpx

from omnicloud_cli.gsm_connection import GSMRequestInterrupted

POLL_INTERVAL = 5
PAGE_LIMIT = 100
MAX_PAGES = 3
TERMINAL_PHASES = frozenset({"Succeeded", "Failed", "Canceled"})

# Log content is program output controlled by the workload.
_TERMINAL_CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


@dataclass(frozen=True)
class LogLine:
    timestamp: str
    moment: datetime
    component: str
    line: str

    @property
    def content(self):
        return self.component, self.line

    def record(self):
        return {
            "type": "log",
            "timestamp": self.timestamp,
            "componentName": self.component,
            "line": self.line,
        }


def _parse_log(value):
    try:
        timestamp = value["timestamp"]
        component = value["componentName"]
        body = value["line"]
        moment = datetime.fromisoformat(timestamp)
        if (
            moment.tzinfo is not None
            and isinstance(component, str)
            and isinstance(body, str)
        ):
            return LogLine(timestamp, moment, component, body)
    except (KeyError, TypeError, ValueError):
        pass
    raise ValueError("GSM returned an invalid Run log line.")


async def _recent_logs(client, run_id, component, limit, boundary, *, bootstrap):
    """Read enough successive pages to include the entire boundary timestamp."""
    pages = []
    cursor = None
    seen_cursors = set()
    truncated = False
    initial = None
    for _ in range(MAX_PAGES):
        reply = await client.get_logs(
            run_id, component_name=component, limit=limit, cursor=cursor
        )
        if not isinstance(reply, dict) or not isinstance(reply.get("logs"), list):
            raise ValueError("GSM returned an invalid Run log page.")
        entries = [_parse_log(row) for row in reply["logs"]]
        next_cursor = reply.get("nextCursor")
        if next_cursor is not None and not isinstance(next_cursor, str):
            raise ValueError("GSM returned an invalid Run log cursor.")
        if next_cursor and next_cursor in seen_cursors:
            # This page could repeat already retrieved entries.
            break
        pages.append(entries)
        if bootstrap and initial is None:
            initial = entries
            if not entries:
                break
            # Seed all occurrences of the newest timestamp, even on older pages.
            # Only the latest page is printed when the follower starts.
            boundary = entries[-1].moment
        if not next_cursor or (
            boundary is not None and any(row.moment < boundary for row in entries)
        ):
            truncated = False
            break
        truncated = True
        seen_cursors.add(next_cursor)
        cursor = next_cursor
    # Each page is oldest-first, while the cursor walks toward older pages.
    entries = [row for page in reversed(pages) for row in page]
    return entries, truncated, initial


class LogBoundary:
    def __init__(self):
        self.moment = None
        self.seen = Counter()

    def advance(self, entries, truncated):
        if not entries:
            return False, []
        latest = entries[-1].moment
        if self.moment is None:
            self.moment = latest
            self.seen = Counter(row.content for row in entries if row.moment == latest)
            return truncated, entries
        if latest < self.moment:
            # A temporarily behind snapshot must not move the boundary backward.
            return False, []
        boundary_counts = Counter(
            row.content for row in entries if row.moment == self.moment
        )
        remaining = self.seen.copy()
        fresh = []
        for row in entries:
            if row.moment < self.moment:
                continue
            if row.moment == self.moment and remaining[row.content]:
                remaining[row.content] -= 1
            else:
                fresh.append(row)
        # Identical entries at the shared timestamp retain their multiplicity.
        gap = bool(fresh) and (truncated or not self.seen <= boundary_counts)
        if latest == self.moment:
            self.seen |= boundary_counts
        else:
            self.moment = latest
            self.seen = Counter(row.content for row in entries if row.moment == latest)
        return gap, fresh


def _emit(record, as_json):
    if as_json:
        print(json.dumps(record), flush=True)
    elif record["type"] == "log":
        text = f"{record['timestamp']} {record['componentName']} {record['line']}"
        print(
            _TERMINAL_CONTROLS.sub(lambda match: repr(match[0])[1:-1], text), flush=True
        )
    elif record["type"] == "gap":
        print(
            "Log gap: retained output could not be recovered within the follow limit.",
            file=sys.stderr,
            flush=True,
        )
    elif record["state"] == "finished":
        print(f"Run finished: {record['phase']}.", file=sys.stderr, flush=True)
    elif record["state"] == "reconnecting":
        print("Log feed unavailable; retrying.", file=sys.stderr, flush=True)
    else:
        print("Following Run logs.", file=sys.stderr, flush=True)


def _retryable(error):
    if isinstance(error, (GSMRequestInterrupted, httpx.TransportError)):
        return True
    if isinstance(error, httpx.HTTPStatusError):
        status = error.response.status_code
        return status in {408, 429} or 500 <= status <= 599
    return False


async def follow_run_logs(client, *, run_id, component, limit, as_json, begin_poll):
    boundary = LogBoundary()
    connected = None
    initialized = False
    terminal_phase = None
    while True:
        begin_poll()
        try:
            if terminal_phase is None:
                run = await client.get_run(run_id)
                phase = run.get("phase") if isinstance(run, dict) else None
                if not isinstance(phase, str):
                    raise ValueError("GSM returned a Run without a phase.")
                if phase in TERMINAL_PHASES:
                    terminal_phase = phase
            entries, truncated, initial = await _recent_logs(
                client,
                run_id,
                component,
                limit or PAGE_LIMIT,
                boundary.moment,
                bootstrap=not initialized,
            )
        except (GSMRequestInterrupted, httpx.HTTPError) as error:
            if not _retryable(error):
                raise
            if connected is not False:
                _emit({"type": "status", "state": "reconnecting"}, as_json)
            connected = False
        else:
            if connected is not True:
                _emit({"type": "status", "state": "connected"}, as_json)
            connected = True
            initialized = True
            gap, fresh = boundary.advance(entries, truncated)
            if gap and initial is None:
                _emit({"type": "gap", "reason": "continuity_unavailable"}, as_json)
            lines = fresh if initial is None else initial
            for row in lines:
                _emit(row.record(), as_json)
            if terminal_phase is not None:
                _emit(
                    {"type": "status", "state": "finished", "phase": terminal_phase},
                    as_json,
                )
                return
        await asyncio.sleep(POLL_INTERVAL)
