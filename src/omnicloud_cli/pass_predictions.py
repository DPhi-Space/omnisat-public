"""Optional ground forecasts, using the existing onboard identity only."""

import asyncio
import time
from datetime import datetime

import httpx


class PassPredictions:
    def __init__(self, queue):
        self.queue = queue
        self.value = None
        self.task = None
        self.last_refresh = float("-inf")
        self.identity = None
        self.unsupported = False
        self.received = None

    def clear(self):
        self.value = None
        self.received = None
        if self.task:
            self.task.cancel()

    def changed(self):
        q = self.queue
        if q.clients is None or (self.identity and self.identity[1] != q.status.mode):
            self.clear()
        elif (q.active or q.pending) and self.task:
            self.task.cancel()

    async def run(self):
        q = self.queue
        async with httpx.AsyncClient(
            verify=getattr(q.status, "verify", True),
            timeout=20,
            trust_env=False,
            follow_redirects=False,
        ) as http:
            try:
                while True:
                    if q.clients is None or q.authentication != "authenticated":
                        self.clear()
                        self.identity = None
                    elif not self.unsupported and getattr(
                        q.clients[0], "access_token", None
                    ):
                        self.task = asyncio.create_task(self.poll(http))
                        try:
                            await self.task
                        except asyncio.CancelledError:
                            if asyncio.current_task().cancelling():
                                raise
                        finally:
                            self.task = None
                    await asyncio.sleep(1)
            finally:
                self.clear()

    async def poll(self, http):
        q = self.queue
        token = q.clients[0].access_token
        identity = (token, q.status.mode)
        if self.identity != identity:
            self.value = None
            self.last_refresh = float("-inf")
            self.identity = identity
        headers = {"Authorization": "Bearer " + token, "X-GSM-Mode": q.status.mode}
        base = q.status.url + "/gsm/predictions/passes"
        refresh = (
            not q.active
            and not q.pending
            and time.monotonic() - self.last_refresh >= 60
            and (q.status.mode == "dev" or q.status.connection == "connected")
        )
        try:
            if refresh:
                self.last_refresh = time.monotonic()
                response = await http.post(base + "/refresh", headers=headers)
            else:
                response = await http.get(base, headers=headers)
            if response.status_code in (404, 405):
                self.unsupported = True
            response.raise_for_status()
            value = response.json()
            if not isinstance(value, dict):
                raise ValueError("invalid forecast")
            if value.get("status") not in {"current", "unavailable"}:
                raise ValueError("invalid forecast")
            if value["status"] == "current":
                current = datetime.fromisoformat(value["simulation_time"])
                horizon = datetime.fromisoformat(value["horizon_end"])
                if (
                    current.tzinfo is None
                    or horizon.tzinfo is None
                    or current >= horizon
                ):
                    raise ValueError("invalid forecast times")
                for band in ("sband", "xband"):
                    window = value["bands"][band]
                    if window:
                        start = datetime.fromisoformat(window["start"])
                        end = datetime.fromisoformat(window["end"])
                        if (
                            start.tzinfo is None
                            or end.tzinfo is None
                            or not start < end <= horizon
                            or end <= current
                        ):
                            raise ValueError("invalid window")
                        if not isinstance(window["station"], str):
                            raise ValueError("invalid station")
            self.value = value
            self.received = time.monotonic()
        except (httpx.HTTPError, ValueError, TypeError, KeyError):
            self.value = None
        q.invalidate()

    def fragments(self, width):
        if self.unsupported or self.queue.clients is None or width < 36:
            return []
        value = self.value
        if self.received is None or time.monotonic() - self.received > 5:
            value = None
        parts = []
        for band, label in (("sband", "S-band"), ("xband", "X-band")):
            text = "estimate unavailable"
            if value and value["status"] == "current":
                window = value["bands"][band]
                text = "none in forecast"
                if window:
                    start = datetime.fromisoformat(window["start"])
                    end = datetime.fromisoformat(window["end"])
                    current = datetime.fromisoformat(value["simulation_time"])
                    opened = (
                        "now" if start <= current else start.strftime("%m-%d %H:%M")
                    )
                    text = f"{opened}–{end:%m-%d %H:%M} sim UTC"
                    if width >= 140:
                        station = "".join(
                            c for c in window["station"] if c.isprintable()
                        )
                        text += " · " + station
            parts.append(f"{label} visibility: {text}")
        text = " | ".join(parts)
        if len(text) > width:
            compact = []
            for band, label in (("sband", "S"), ("xband", "X")):
                detail = "unavailable"
                if value and value["status"] == "current":
                    window = value["bands"][band]
                    detail = "none in forecast"
                    if window:
                        start = datetime.fromisoformat(window["start"])
                        end = datetime.fromisoformat(window["end"])
                        current = datetime.fromisoformat(value["simulation_time"])
                        fmt = (
                            "%H:%M"
                            if start.date() == end.date() == current.date()
                            else "%m-%d %H:%M"
                        )
                        opened = "now" if start <= current else start.strftime(fmt)
                        detail = opened + "–" + end.strftime(fmt)
                compact.append(f"{label}-band: {detail}")
            text = "Predicted visibility · " + " | ".join(compact) + " sim UTC"
        if len(text) > width:
            text = "S/X-band visibility: " + (
                "estimates available (widen terminal)"
                if value and value["status"] == "current"
                else "estimate unavailable"
            )
        return [("", "\n" + text[:width])]
