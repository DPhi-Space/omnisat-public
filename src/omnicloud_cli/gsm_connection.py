"""Connection waiting and conservative per-request dispatch evidence."""

import asyncio
import sys
import time

import httpx
from prompt_toolkit.formatted_text import fragment_list_to_text

from omnicloud_cli.status_display import status_fragments


class GSMStatus:
    """Poll the public status endpoint without exposing request details."""

    def __init__(self, url, mode, verify):
        self.url, self.mode = url, mode
        self.connection = "GSM unreachable"
        self.client = httpx.AsyncClient(verify=verify, timeout=5, trust_env=False)
        self.invalidate = lambda: None

    def label(self):
        return fragment_list_to_text(self.formatted_label())

    def formatted_label(self):
        return status_fragments(self.mode, self.connection)

    async def poll_once(self):
        try:
            response = await self.client.get(self.url + "/gsm/status")
            response.raise_for_status()
            value = response.json().get("connection")
            if value not in {"connected", "disconnected", "unknown"}:
                raise ValueError("invalid status")
        except (httpx.HTTPError, ValueError, AttributeError, TypeError):
            value = "GSM unreachable"
        if value != self.connection:
            self.connection = value
            self.invalidate()

    async def run(self):
        while True:
            await self.poll_once()
            await asyncio.sleep(1)


class GSMTransport(httpx.AsyncBaseTransport):
    def __init__(self, url, mode, wait_timeout, verify, request_timeout=120.0):
        self.url, self.mode = url, mode
        self.wait_timeout = wait_timeout
        self.remaining = wait_timeout
        self.request_timeout = request_timeout
        self.transport = httpx.AsyncHTTPTransport(verify=verify, retries=0)
        self.status_client = httpx.AsyncClient(
            verify=verify, timeout=5, trust_env=False
        )
        self.dispatched = 0

    def begin_command(self):
        """Start a sequential command, including any authentication refresh."""
        self.remaining = self.wait_timeout
        self.dispatched = 0

    def unsent(self):
        prefix = (
            "Command not sent"
            if not self.dispatched
            else "Command incomplete; earlier requests may have executed"
        )
        return RuntimeError(prefix + ": connection unavailable or waiting timed out.")

    async def wait(self):
        if self.mode == "dev":
            return
        reported = False
        while True:
            if self.remaining is not None and self.remaining <= 0:
                raise self.unsent()
            started = time.monotonic()
            try:
                response = await self.status_client.get(
                    self.url + "/gsm/status",
                    timeout=min(5, self.remaining) if self.remaining is not None else 5,
                )
                if (
                    response.status_code == 200
                    and response.json().get("connection") == "connected"
                    and (
                        self.remaining is None
                        or time.monotonic() - started < self.remaining
                    )
                ):
                    return
            except (httpx.HTTPError, ValueError, AttributeError):
                pass
            finally:
                if self.remaining is not None:
                    self.remaining -= time.monotonic() - started
            if not reported:
                print("Waiting for communication...", file=sys.stderr)
                reported = True
            delay = min(1, max(0, self.remaining)) if self.remaining is not None else 1
            started = time.monotonic()
            await asyncio.sleep(delay)
            if self.remaining is not None:
                self.remaining -= time.monotonic() - started

    async def handle_async_request(self, request):
        while True:
            await self.wait()
            timeouts = request.extensions.setdefault("timeout", {})
            for key in ("connect", "read", "write"):
                current = timeouts.get(key)
                timeouts[key] = max(current or 0, self.request_timeout)
            try:
                response = await self.transport.handle_async_request(request)
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
                raise self.unsent() from None
            except httpx.TransportError:
                raise RuntimeError(
                    "Outcome unknown: execution may have occurred, but its response may have been lost. Do not automatically retry."
                ) from None
            dispatch = response.headers.get("X-GSM-Dispatch")
            if dispatch == "not-sent" and response.status_code in (502, 503):
                await response.aclose()
                if (
                    response.status_code == 503
                    and self.mode == "realistic"
                    and isinstance(request.stream, httpx.ByteStream)
                ):
                    # Only repeat reusable bodies after an explicit pre-dispatch refusal.
                    started = time.monotonic()
                    await asyncio.sleep(
                        min(1, max(0, self.remaining))
                        if self.remaining is not None
                        else 1
                    )
                    if self.remaining is not None:
                        self.remaining -= time.monotonic() - started
                    continue
                raise self.unsent()
            if dispatch == "outcome-unknown":
                await response.aclose()
                raise RuntimeError(
                    "Outcome unknown: execution may have occurred, but its response may have been lost. Do not automatically retry."
                )
            self.dispatched += int(
                response.status_code < 400 and "/keycloak/" not in request.url.path
            )
            if response.status_code < 400:
                response.stream = OutcomeStream(response.stream)
            return response

    async def aclose(self):
        await self.transport.aclose()
        await self.status_client.aclose()


class OutcomeStream(httpx.AsyncByteStream):
    def __init__(self, stream):
        self.stream = stream

    async def __aiter__(self):
        try:
            async for chunk in self.stream:
                yield chunk
        except httpx.TransportError:
            raise RuntimeError(
                "Outcome unknown: execution may have occurred, but its response may have been lost. Do not automatically retry."
            ) from None

    async def aclose(self):
        await self.stream.aclose()


class BorrowedTransport(httpx.AsyncBaseTransport):
    """Keep the session-owned transport alive across client/login lifetimes."""

    def __init__(self, transport):
        self.transport = transport

    async def handle_async_request(self, request):
        return await self.transport.handle_async_request(request)

    async def aclose(self):
        pass
