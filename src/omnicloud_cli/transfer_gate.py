"""Shared session-bound ticket lifecycle, with direction-specific byte delivery."""

import asyncio
import hashlib
from contextlib import asynccontextmanager

import httpx

from omnicloud_cli.keycloak_auth import refresh_after_response
from omnicloud_cli.support import annotate
from omnicloud_cli.transfer_progress import report


class TransferOutcomeUnknown(RuntimeError):
    """The operation may have run. Do not dispatch the next queued command."""


class TransferCanceled(asyncio.CancelledError):
    """Ground confirmed a station cancellation before onboard preparation."""


class TransferGate:
    def __init__(self, http, endpoint, client):
        self.http, self.endpoint, self.client = http, endpoint.rstrip("/"), client
        self.before_send = lambda: None
        self.enabled = lambda: True

    @staticmethod
    def check(response, *, submission=False, staged=False):
        if response.status_code in {404, 405}:
            raise annotate(
                RuntimeError(
                    "This endpoint requires an upgrade for REAL transfers."
                    if submission
                    else "Transfer ticket unavailable; the service may have restarted. Explicitly resubmit."
                ),
                response=response,
            )
        response.raise_for_status()
        value = response.json()
        if value["phase"] in {"failed", "expired", "canceled"}:
            # Older station servers do not distinguish rejection from a lost
            # import reply. Never infer certainty from a human-readable reason.
            unknown = value.get("outcome_unknown")
            if unknown is True or (staged and unknown is not False):
                raise annotate(
                    TransferOutcomeUnknown(
                        value.get("reason") or TransferGate.unknown_upload()
                    ),
                    response=response,
                )
            raise annotate(
                RuntimeError(
                    value.get("reason") or "Transfer ended; explicitly resubmit."
                ),
                response=response,
            )
        return value

    async def ticket_request(self, method, url, headers):
        response = await self.http.request(method, url, headers=headers)
        if response.status_code == 401 and self.client._refresh_access_token:
            self.client._access_token = await refresh_after_response(
                self.client._refresh_access_token, response
            )
            response = await self.http.request(
                method,
                url,
                headers={
                    **headers,
                    "Authorization": f"Bearer {self.client.access_token}",
                },
            )
        return response

    @asynccontextmanager
    async def ticket(self, direction, payload, progress):
        base = self.endpoint + "/gsm/transfers"
        report(progress, direction, total=payload.get("size"), phase="submitting")
        for attempt in range(2):
            response = await self.http.post(
                base + "/" + direction,
                headers={
                    "Authorization": "Bearer " + self.client.access_token,
                    "X-GSM-Mode": "real",
                    "X-GSM-Transfer": "station",
                },
                json=payload,
            )
            if (
                response.status_code == 401
                and attempt == 0
                and self.client._refresh_access_token
            ):
                self.client._access_token = await refresh_after_response(
                    self.client._refresh_access_token, response
                )
                continue
            break
        value = self.check(response, submission=True)
        ticket_id = value["id"]
        url = base + "/" + ticket_id
        headers = {"X-Transfer-Receipt": value["receipt"], "X-GSM-Mode": "real"}

        station = value.get("transport") == "station"
        stage = station and direction == "uplink"

        def credentials():
            return (
                {**headers, "Authorization": f"Bearer {self.client.access_token}"}
                if station
                else headers
            )

        async def poll(method, suffix=""):
            nonlocal preparation_possible, lost_status
            if station and method == "POST":
                # A keepalive can start preparation even if its reply is lost.
                preparation_possible = True
            try:
                reply = await self.ticket_request(method, url + suffix, credentials())
                if sent or preparation_possible:
                    reply.raise_for_status()
                status = self.check(reply, staged=sent)
                if sent and method == "GET" and status["phase"] != "completed":
                    report(
                        progress,
                        direction,
                        status["earned_bytes"],
                        status["total_bytes"],
                        status["phase"],
                        queue_position=status["queue_position"],
                    )
                return status
            except (
                httpx.HTTPError,
                OSError,
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
            ) as exc:
                if sent:
                    raise TransferOutcomeUnknown(self.unknown_upload()) from exc
                lost_status = exc if preparation_possible else None
                raise

        sent = canceled = preparation_possible = False
        lost_status = None

        async def heartbeat():
            while True:
                await asyncio.sleep(value.get("heartbeat_seconds", 5))
                await poll("POST", "/keepalive")

        try:
            async with asyncio.TaskGroup() as tasks:
                keepalive = tasks.create_task(heartbeat())
                try:
                    while value["phase"] != ("staging" if stage else "ready"):
                        fetching = value["phase"] in {"fetching", "fetch_queued"}
                        report(
                            progress,
                            direction,
                            value.get("fetched_bytes", 0)
                            if fetching
                            else value["earned_bytes"],
                            None if fetching else value["total_bytes"],
                            value["phase"],
                            queue_position=value["queue_position"],
                        )
                        await asyncio.sleep(1)
                        value = await poll("GET")
                    # Heartbeats can observe an import before the PUT reply.
                    sent = stage
                    yield url, headers, value
                    if stage:
                        # A station accepted the bytes. Only a committed import is success.
                        while True:
                            value = await poll("GET")
                            if value["phase"] == "completed":
                                break
                            await asyncio.sleep(1)
                finally:
                    keepalive.cancel()
        except ExceptionGroup as error:
            # A failed import poll can also require signing in again.
            failure = error.exceptions[0]
            raise failure from failure.__cause__
        except asyncio.CancelledError:
            canceled = True
            raise
        finally:
            reply = None
            try:
                reply = await asyncio.wait_for(
                    self.http.delete(url, headers=credentials()),
                    timeout=3,
                )
            except (httpx.HTTPError, TimeoutError):
                pass  # Abrupt disconnects fall back to the ground lease.
            except asyncio.CancelledError:
                if not station:
                    raise
                canceled = True
            if station and (canceled or lost_status):
                self.check_cancellation(
                    reply, ticket_id, canceled=canceled, cause=lost_status
                )

    @staticmethod
    def check_cancellation(reply, ticket_id, *, canceled, cause):
        if reply is not None and reply.status_code == 200:
            try:
                value = reply.json()
            except ValueError:
                value = None
            if isinstance(value, dict) and value.get("id") == ticket_id:
                phase = value.get("phase")
                if value.get("outcome_unknown") is False:
                    if phase == "canceled":
                        if canceled:
                            raise TransferCanceled
                        return  # Preserve the original poll error.
                    if not canceled and phase in ("failed", "expired"):
                        TransferGate.check(reply)  # Report the definite failure.
                if phase == "canceled":
                    raise TransferOutcomeUnknown(
                        "Ground canceled. Onboard outcome unconfirmed."
                    ) from cause
        raise TransferOutcomeUnknown(
            "Cancellation unconfirmed. Inspect remote work before retrying."
        ) from cause

    async def upload(self, volume, path, total, content, progress):
        async with self.ticket(
            "uplink", {"volume": volume, "path": path, "size": total}, progress
        ) as (url, headers, value):
            report(progress, "uplink", total, total, "authenticating")
            if self.client._refresh_access_token is not None:
                self.client._access_token = await self.client._refresh_access_token()
            self.before_send()
            try:
                response = await self.http.put(
                    url + "/content",
                    headers={
                        **headers,
                        "Authorization": "Bearer " + self.client.access_token,
                        "Content-Type": "application/octet-stream",
                    },
                    content=content(),
                    timeout=None,
                )
                response.raise_for_status()
                if value.get("transport") == "station" and response.status_code != 202:
                    raise TransferOutcomeUnknown(self.unknown_upload())
            except httpx.HTTPStatusError as error:
                if error.response.status_code == 401:
                    raise  # Require login without replaying the upload.
                if error.response.status_code < 500:
                    raise annotate(
                        RuntimeError(
                            f"Upload rejected (HTTP {error.response.status_code}): "
                            + error.response.text[:500]
                            + ". Explicit retry restarts simulated progress."
                        ),
                        response=error.response,
                    ) from None
                raise annotate(
                    TransferOutcomeUnknown(self.unknown_upload()),
                    response=error.response,
                ) from None
            except httpx.HTTPError as error:
                raise annotate(
                    TransferOutcomeUnknown(self.unknown_upload()), cause=error
                ) from None

    @staticmethod
    def unknown_upload():
        return (
            "Outcome unknown: the file may already have been written. "
            "Inspect before explicitly retrying; a retry restarts simulated progress."
        )

    async def download(self, volume, path, destination, progress):
        async with self.ticket(
            "downlink", {"volume": volume, "path": path}, progress
        ) as (url, headers, value):
            total = value["total_bytes"]
            report(progress, "downlink", total, total, "authenticating")
            for attempt in range(2):
                async with self.http.stream(
                    "GET",
                    url + "/content",
                    headers={
                        **headers,
                        "Authorization": "Bearer " + self.client.access_token,
                        "Accept-Encoding": "identity",
                    },
                    timeout=None,
                ) as response:
                    # A 401 has not claimed the cached file. Refresh uses normal GEO ISL.
                    if (
                        response.status_code == 401
                        and attempt == 0
                        and self.client._refresh_access_token
                    ):
                        report(progress, "downlink", total, total, "authenticating")
                        self.client._access_token = await refresh_after_response(
                            self.client._refresh_access_token, response
                        )
                        continue
                    if not response.is_success:
                        await response.aread()
                    response.raise_for_status()
                    self.before_send()
                    digest = (
                        hashlib.sha256()
                        if value.get("transport") == "station"
                        else None
                    )
                    count = 0
                    report(progress, "downlink", 0, total, "receiving")
                    async for chunk in response.aiter_bytes(16 * 1024):
                        if digest:
                            digest.update(chunk)
                        count += len(chunk)
                        if count > total:
                            raise annotate(
                                RuntimeError(
                                    "Download size changed; explicitly resubmit."
                                ),
                                response=response,
                            )
                        await asyncio.to_thread(destination.write, chunk)
                        report(progress, "downlink", count, total, "receiving")
                    if count != total:
                        raise annotate(
                            RuntimeError("Download incomplete; explicitly resubmit."),
                            response=response,
                        )
                    if digest and digest.hexdigest() != value.get("sha256"):
                        raise RuntimeError(
                            "Downlink checksum mismatch. Destination left unchanged."
                        )
                    report(progress, "downlink", count, total, "saving")
                    return count
            raise RuntimeError("Downlink authentication retry failed")
