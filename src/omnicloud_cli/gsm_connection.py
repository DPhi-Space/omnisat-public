"""Connection waiting and conservative per-request dispatch evidence."""

import asyncio
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

import httpx
from prompt_toolkit.formatted_text import fragment_list_to_text

from omnicloud_cli.status_display import status_fragments
from omnicloud_cli.support import VERSION_HEADER, annotate, ground_request_id
from omnicloud_cli.transfer_gate import TransferOutcomeUnknown


class GSMRequestInterrupted(RuntimeError):
    """A request could not be sent or its response could not be confirmed."""


class DevModeForbiddenError(RuntimeError):
    """A definite ground mode refusal, rather than an authentication failure."""

    def __init__(self, *, retry_safe=True):
        self.retry_safe = retry_safe
        message = (
            "DEV mode is disabled on this endpoint. Switch to REAL or ask "
            "the operator to enable DEV."
        )
        if not retry_safe:
            message = (
                "DEV mode is disabled on this endpoint. Earlier requests may "
                "have executed; inspect the outcome before retrying."
            )
        super().__init__(message)


def has_unknown_outcome(error):
    if isinstance(error, TransferOutcomeUnknown):
        return True
    if isinstance(error, DevModeForbiddenError):
        return not error.retry_safe
    detail = str(error)
    return "Outcome unknown" in detail or "earlier requests may have executed" in detail


class GSMStatus:
    """Poll the public status endpoint without exposing request details."""

    def __init__(self, url, mode, verify):
        self.url, self.mode = url, mode
        self.verify = verify
        self.connection = "GSM unreachable"
        self.client = httpx.AsyncClient(verify=verify, timeout=5, trust_env=False)
        self.invalidate = lambda: None
        # The workspace supplies the current token and its coordinated refresh.
        self.credentials = lambda: (None, None)

    def label(self):
        return fragment_list_to_text(self.formatted_label())

    def formatted_label(self):
        return status_fragments(self.mode, self.connection)

    async def _poll(self, token, refresh):
        url = self.url + "/gsm/status"
        headers = {
            "Authorization": "Bearer " + token,
            "Accept": "application/json",
            **VERSION_HEADER,
        }
        response = await self.client.get(url, headers=headers)
        if response.status_code == 401 and refresh is not None:
            if self.credentials()[1] is not refresh:
                return "GSM unreachable"
            token = await refresh(token)
            headers["Authorization"] = "Bearer " + token
            response = await self.client.get(url, headers=headers)
        response.raise_for_status()
        value = response.json().get("connection")
        if value not in {"connected", "disconnected", "unknown"}:
            raise ValueError("invalid status")
        return value

    async def poll_once(self):
        token, refresh = self.credentials()
        value = "GSM unreachable"
        if token:
            try:
                value = await self._poll(token, refresh)
            except (httpx.HTTPError, ValueError, AttributeError, TypeError):
                pass
        # A reply from the previous sign-in must not update the new session.
        if self.credentials()[1] is refresh and value != self.connection:
            self.connection = value
            self.invalidate()

    async def run(self):
        while True:
            await self.poll_once()
            await asyncio.sleep(1)


@dataclass
class OperationContext:
    mode: str
    remaining: float | None
    dispatched: int = 0
    service_started: bool = False
    command_canceled: bool = False
    waiting: bool = False


def _operation_field(name):
    def get(self):
        return getattr(self._operation.get() or self._default_operation, name)

    def set(self, value):
        setattr(self._operation.get() or self._default_operation, name, value)

    return property(get, set)


class GSMTransport(httpx.AsyncBaseTransport):
    """Operation contexts isolate routing, wait budgets, and dispatch evidence.

    Cancellation and the send boundary run on the same event loop without an
    intervening await. Once any service send starts, local cancellation stays
    disabled for the rest of the command, including refreshes and safe retries.
    """

    def __init__(self, url, mode, wait_timeout, verify, request_timeout=120.0):
        self._operation = ContextVar("gsm_operation", default=None)
        self._default_operation = OperationContext(mode, wait_timeout)
        self.url, self.mode = url, mode
        self.wait_timeout = wait_timeout
        self.remaining = wait_timeout
        self.request_timeout = request_timeout
        self.transport = httpx.AsyncHTTPTransport(verify=verify, retries=0)
        self.refresh_status_token = None
        self.status_client = httpx.AsyncClient(
            verify=verify, timeout=5, trust_env=False
        )
        self.dispatched = 0
        self.service_started = False
        self.command_canceled = False
        self.waiting = False
        self.invalidate = lambda: None
        self.access_token = lambda: None

    mode = _operation_field("mode")
    remaining = _operation_field("remaining")
    dispatched = _operation_field("dispatched")
    service_started = _operation_field("service_started")
    command_canceled = _operation_field("command_canceled")
    waiting = _operation_field("waiting")

    @contextmanager
    def operation(self, context):
        """Bind execution state without changing another operation's routing."""
        token = self._operation.set(context)
        try:
            yield context
        finally:
            self._operation.reset(token)

    def begin_command(self, mode=None):
        """Start a sequential command, including any authentication refresh."""
        if mode is not None:
            self.mode = mode
        self.remaining = self.wait_timeout
        self.dispatched = 0
        self.service_started = False
        self.command_canceled = False
        self.set_waiting(False)

    def cancel_before_dispatch(self):
        """Atomically close the send gate; the queue then cancels its local task."""
        if self.service_started:
            return False
        self.command_canceled = True
        return True

    def set_waiting(self, waiting):
        if self.waiting != waiting:
            self.waiting = waiting
            self.invalidate()

    def unsent(self):
        prefix = (
            "Command not sent"
            if not self.dispatched
            else "Command incomplete; earlier requests may have executed"
        )
        return GSMRequestInterrupted(
            prefix + ": connection unavailable or waiting timed out."
        )

    async def wait(self):
        try:
            await self._wait()
        finally:
            self.set_waiting(False)

    async def _wait(self):
        if self.mode == "dev":
            return
        self.set_waiting(True)
        while True:
            if self.remaining is not None and self.remaining <= 0:
                raise self.unsent()
            started = time.monotonic()
            try:
                token = self.access_token()
                response = await self.status_client.get(
                    self.url + "/gsm/status",
                    headers={
                        "Accept": "application/json",
                        **({"Authorization": "Bearer " + token} if token else {}),
                    },
                    timeout=min(5, self.remaining) if self.remaining is not None else 5,
                )
                if response.status_code == 401 and token and self.refresh_status_token:
                    await self.refresh_status_token(token)
                if response.status_code == 403:
                    raise RuntimeError("Ground access denied")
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
            delay = min(1, max(0, self.remaining)) if self.remaining is not None else 1
            started = time.monotonic()
            await asyncio.sleep(delay)
            if self.remaining is not None:
                self.remaining -= time.monotonic() - started

    async def handle_async_request(self, request):
        if request.url.copy_with(path="/", query=None) != httpx.URL(self.url + "/"):
            raise ValueError(
                "Ground request destination does not match the configured origin"
            )
        last_request_id = None
        while True:
            try:
                await self.wait()
            except RuntimeError as error:
                raise annotate(error, request_id=last_request_id) from None
            request.headers.update(VERSION_HEADER)
            request.headers["X-GSM-Mode"] = self.mode
            request.headers["Accept"] = "application/json"
            timeouts = request.extensions.setdefault("timeout", {})
            for key in ("connect", "read", "write"):
                current = timeouts.get(key)
                timeouts[key] = max(current or 0, self.request_timeout)
            # No await between checking cancellation and recording the send.
            # Authentication can be canceled locally; this does not undo tokens.
            if self.command_canceled:
                raise asyncio.CancelledError
            if "/keycloak/" not in request.url.path:
                self.service_started = True
                self.invalidate()
            try:
                response = await self.transport.handle_async_request(request)
            except (
                httpx.ConnectError,
                httpx.ConnectTimeout,
                httpx.PoolTimeout,
            ) as error:
                raise annotate(self.unsent(), cause=error) from None
            except httpx.TransportError:
                raise GSMRequestInterrupted(
                    "Outcome unknown: execution may have occurred, but its response may have been lost. Do not automatically retry."
                ) from None
            last_request_id = ground_request_id(response)
            dispatch = response.headers.get("X-GSM-Dispatch")
            if (
                self.mode == "dev"
                and dispatch == "not-sent"
                and response.status_code == 403
            ):
                await response.aread()
                try:
                    payload = response.json()
                except ValueError:
                    payload = None
                if (
                    isinstance(payload, dict)
                    and payload.get("error_code") == "dev_mode_forbidden"
                ):
                    await response.aclose()
                    raise annotate(
                        DevModeForbiddenError(retry_safe=self.dispatched == 0),
                        response=response,
                    )
            if dispatch == "not-sent" and response.status_code in (502, 503):
                await response.aclose()
                if (
                    response.status_code == 503
                    and self.mode == "real"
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
                raise annotate(self.unsent(), response=response)
            if dispatch == "outcome-unknown":
                await response.aclose()
                raise annotate(
                    GSMRequestInterrupted(
                        "Outcome unknown: execution may have occurred, but its response may have been lost. Do not automatically retry."
                    ),
                    response=response,
                )
            self.dispatched += int(
                response.status_code < 400 and "/keycloak/" not in request.url.path
            )
            if response.status_code < 400:
                response.stream = OutcomeStream(response.stream, last_request_id)
            return response

    async def aclose(self):
        await self.transport.aclose()
        await self.status_client.aclose()


class OutcomeStream(httpx.AsyncByteStream):
    def __init__(self, stream, request_id=None):
        self.stream = stream
        self.request_id = request_id

    async def __aiter__(self):
        try:
            async for chunk in self.stream:
                yield chunk
        except httpx.TransportError as error:
            raise annotate(
                GSMRequestInterrupted(
                    "Outcome unknown: execution may have occurred, but its response may have been lost. Do not automatically retry."
                ),
                cause=error,
                request_id=self.request_id,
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
