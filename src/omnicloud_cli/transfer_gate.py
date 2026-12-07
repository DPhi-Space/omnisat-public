"""Shared session-bound ticket lifecycle, with direction-specific byte delivery."""

import asyncio
from contextlib import asynccontextmanager

import httpx

from omnicloud_cli.keycloak_auth import refresh_after_response
from omnicloud_cli.support import annotate
from omnicloud_cli.transfer_progress import report


class TransferGate:
    def __init__(self, http, endpoint, client):
        self.http, self.endpoint, self.client = http, endpoint.rstrip("/"), client
        self.before_send = lambda: None
        self.enabled = lambda: True

    @staticmethod
    def check(response, *, submission=False):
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
                headers={**headers, "Authorization": f"Bearer {self.client.access_token}"},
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
        url = base + "/" + value["id"]
        headers = {"X-Transfer-Receipt": value["receipt"], "X-GSM-Mode": "real"}

        async def heartbeat():
            while True:
                await asyncio.sleep(value.get("heartbeat_seconds", 5))
                self.check(
                    await self.ticket_request("POST", url + "/keepalive", headers)
                )

        try:
            async with asyncio.TaskGroup() as tasks:
                keepalive = tasks.create_task(heartbeat())
                try:
                    while value["phase"] != "ready":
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
                        value = self.check(
                            await self.ticket_request("GET", url, headers)
                        )
                    yield url, headers, value
                finally:
                    keepalive.cancel()
        except ExceptionGroup as error:
            raise error.exceptions[0] from None
        finally:
            try:
                await asyncio.wait_for(
                    self.http.delete(url, headers=headers), timeout=3
                )
            except (httpx.HTTPError, TimeoutError):
                pass  # Abrupt disconnects fall back to the ground lease.

    async def upload(self, volume, path, total, content, progress):
        async with self.ticket(
            "uplink", {"volume": volume, "path": path, "size": total}, progress
        ) as (url, headers, _):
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
            except httpx.HTTPStatusError as error:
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
                    RuntimeError(self.unknown_upload()), response=error.response
                ) from None
            except httpx.HTTPError as error:
                raise annotate(
                    RuntimeError(self.unknown_upload()), cause=error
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
                    count = 0
                    report(progress, "downlink", 0, total, "receiving")
                    async for chunk in response.aiter_bytes(16 * 1024):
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
                    report(progress, "downlink", count, total, "saving")
                    return count
            raise RuntimeError("Downlink authentication retry failed")
