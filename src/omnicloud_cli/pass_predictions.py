"""Optional ground forecasts, using the existing onboard identity only."""

import asyncio
import time
from datetime import datetime

import httpx

from omnicloud_cli.keycloak_auth import AuthenticationError, refresh_after_response
from omnicloud_cli.tls import tls_context


class PassPredictions:
    def __init__(self, queue):
        self.queue = queue
        self.value = None
        self.task = None
        self.next_refresh = float("-inf")
        self.retry_delay = 2
        self.identity = None
        self.unsupported = False
        self.received = None
        self.unavailable_reason = "forecast unavailable"

    def clear(self):
        self.value = None
        self.received = None
        if self.task:
            self.task.cancel()

    def changed(self):
        q = self.queue
        if q.clients is None or (self.identity and self.identity[1] != q.status.mode):
            self.clear()

    async def run(self):
        q = self.queue
        async with httpx.AsyncClient(
            verify=q.status.verify if hasattr(q.status, "verify") else tls_context(),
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
            self.next_refresh = float("-inf")
            self.retry_delay = 2
            self.identity = identity
        headers = {"Authorization": "Bearer " + token, "X-GSM-Mode": q.status.mode}
        base = q.status.url + "/gsm/predictions/passes"
        refresh = time.monotonic() >= self.next_refresh
        retry = False
        try:
            if refresh:
                response = await http.post(base + "/refresh", headers=headers)
            else:
                response = await http.get(base, headers=headers)
            if response.status_code == 401:
                callback = getattr(q.clients[0], "_refresh_access_token", None)
                if callable(callback):
                    token = await refresh_after_response(callback, response)
                    headers["Authorization"] = "Bearer " + token
                    response = await http.request(
                        "POST" if refresh else "GET",
                        base + "/refresh" if refresh else base,
                        headers=headers,
                    )
                    self.identity = (token, q.status.mode)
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
            self.unavailable_reason = {
                "inputs_unavailable": "orbit data unavailable",
                "refresh_pending": "forecast updating",
                "run_changed": "forecast updating",
            }.get(value.get("reason"), "forecast unavailable")
            retry = value["status"] == "unavailable" and value.get("reason") in {
                "refresh_pending",
                "run_changed",
                "source_unavailable",
            }
            if not refresh and self.retry_delay > 2 and value["status"] == "current":
                self.next_refresh = time.monotonic() + 60
                self.retry_delay = 2
            self.value = value
            self.received = time.monotonic()
        except httpx.HTTPStatusError as exc:
            retry = 500 <= exc.response.status_code < 600
            self.value = None
            self.unavailable_reason = {
                401: "sign-in expired",
                403: "forecast access denied",
                404: "forecasts unsupported",
                405: "forecasts unsupported",
            }.get(exc.response.status_code, "forecast service unavailable")
        except AuthenticationError:
            self.value = None
            self.unavailable_reason = "sign-in expired"
        except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
            retry = isinstance(exc, httpx.RequestError)
            self.value = None
            self.unavailable_reason = "forecast unavailable"
        if refresh:
            self.next_refresh = time.monotonic() + (self.retry_delay if retry else 60)
            self.retry_delay = min(self.retry_delay * 2, 15) if retry else 2
        q.invalidate()

    def band_fragments(self, band, width, indent=0):
        value = self.value
        if (
            self.unsupported
            or self.queue.clients is None
            or self.received is None
            or time.monotonic() - self.received > 5
        ):
            value = None
        label = {"sband": "SBand", "xband": "XBand"}[band]
        indicator, color = "◌", "ansiyellow"
        text = self.unavailable_reason
        station = ""
        if value and value["status"] == "current":
            indicator, color = "○", "ansired"
            text = "none in forecast"
            window = value["bands"][band]
            if window:
                start = datetime.fromisoformat(window["start"])
                end = datetime.fromisoformat(window["end"])
                current = datetime.fromisoformat(value["simulation_time"])
                if start <= current < end:
                    indicator, color = "●", "ansigreen"
                days = (end.date() - start.date()).days
                rollover = f" (+{days}d)" if days else ""
                text = f"{start:%m-%d %H:%M} -> {end:%H:%M}{rollover} UTC"
                if value.get("basis") == "geometric_visibility":
                    text = "visibility " + text
                station = "".join(c for c in window["station"] if c.isprintable())
        prefix = " " * indent + f"{label} "
        detail = " " + text if text else ""
        if station and len(prefix) + 1 + len(detail) + 3 + len(station) <= width:
            detail += " · " + station
        return [
            ("", prefix),
            (color, indicator),
            ("", detail[: max(0, width - len(prefix) - 1)]),
        ]

    def fragments(self, width, indent=0):
        fragments = []
        for band in ("sband", "xband"):
            fragments.append(("", "\n"))
            fragments.extend(self.band_fragments(band, width, indent))
        return fragments
