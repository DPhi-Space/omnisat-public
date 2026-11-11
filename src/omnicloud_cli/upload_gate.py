"""Small session-bound REALISTIC upload handshake; no local transfer store."""

import asyncio

import httpx

from omnicloud_cli.transfer_progress import report


class UploadGate:
    def __init__(self, http, endpoint, client):
        self.http, self.endpoint, self.client = http, endpoint.rstrip("/"), client
        self.before_send = lambda: None
        self.enabled = lambda: True

    @staticmethod
    def check(response, *, submission=False):
        if response.status_code in {404, 405}:
            raise RuntimeError(
                "This endpoint requires an upgrade for REALISTIC uploads."
                if submission
                else "Upload ticket unavailable; the service may have restarted. Explicitly resubmit."
            )
        response.raise_for_status()
        value = response.json()
        if value["phase"] in {"failed", "expired", "canceled"}:
            raise RuntimeError(
                value.get("reason") or "Upload ended; explicitly resubmit."
            )
        return value

    async def upload(self, volume, path, total, content, progress):
        base = self.endpoint + "/gsm/transfers"
        report(progress, "uplink", total=total, phase="submitting")
        for attempt in range(2):
            response = await self.http.post(
                base + "/uplink",
                headers={
                    "Authorization": "Bearer " + self.client.access_token,
                    "X-GSM-Mode": "realistic",
                },
                json={"volume": volume, "path": path, "size": total},
            )
            if (
                response.status_code == 401
                and attempt == 0
                and self.client._refresh_access_token
            ):
                # Authentication refusal creates no ticket. Refresh still uses
                # the session's normal onboard/IDRS transport before resubmitting.
                self.client._access_token = await self.client._refresh_access_token()
                continue
            break
        value = self.check(response, submission=True)
        url = base + "/" + value["id"]
        headers = {"X-Transfer-Receipt": value["receipt"], "X-GSM-Mode": "realistic"}

        async def heartbeat():
            while True:
                await asyncio.sleep(value.get("heartbeat_seconds", 5))
                self.check(await self.http.post(url + "/keepalive", headers=headers))

        try:
            async with asyncio.TaskGroup() as tasks:
                keepalive = tasks.create_task(heartbeat())
                try:
                    while value["phase"] != "ready":
                        report(
                            progress,
                            "uplink",
                            value["earned_bytes"],
                            total,
                            value["phase"],
                            queue_position=value["queue_position"],
                        )
                        await asyncio.sleep(1)
                        value = self.check(await self.http.get(url, headers=headers))
                    report(progress, "uplink", total, total, "authenticating")
                    if self.client._refresh_access_token is not None:
                        self.client._access_token = (
                            await self.client._refresh_access_token()
                        )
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
                        if error.response.status_code >= 500:
                            raise RuntimeError(
                                "Outcome unknown: the file may already have been written. "
                                "Inspect before explicitly retrying; a retry restarts simulated progress."
                            ) from None
                        raise RuntimeError(
                            f"Upload rejected (HTTP {error.response.status_code}): "
                            + error.response.text[:500]
                            + ". Explicit retry restarts simulated progress."
                        ) from None
                    except httpx.HTTPError:
                        raise RuntimeError(
                            "Outcome unknown: the file may already have been written. "
                            "Inspect before explicitly retrying; a retry restarts simulated progress."
                        ) from None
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
