"""A sampled simulation clock; never extrapolate using workstation time."""

import asyncio
import time
from datetime import datetime, timezone

import httpx

from omnicloud_cli.keycloak_auth import refresh_after_response
from omnicloud_cli.tls import tls_context


class SimulationClock:
    def __init__(self, queue):
        self.queue = queue
        self.client = None
        self.sample = None
        self.received = None
        self.wake = asyncio.Event()

    def clear(self):
        self.sample = self.received = None

    def changed(self):
        client = self.queue.clients[0] if self.queue.clients else None
        if client is not self.client:
            self.client = client
            self.clear()
            self.wake.set()

    def label(self):
        if (
            self.queue.clients is None
            or self.sample is None
            or self.received is None
            or time.monotonic() - self.received > 65
        ):
            return "SIM —"
        return f"SIM {self.sample:%m-%d %H:%M} UTC"

    async def poll(self, http):
        client = self.queue.clients[0] if self.queue.clients else None
        if client is None:
            self.clear()
            return
        try:
            response = await http.get(
                self.queue.status.url + "/gsm/telemetry/orbit",
                headers={"Authorization": "Bearer " + client.access_token},
            )
            if response.status_code == 401 and getattr(
                client, "_refresh_access_token", None
            ):
                client._access_token = await refresh_after_response(
                    client._refresh_access_token, response
                )
                response = await http.get(
                    self.queue.status.url + "/gsm/telemetry/orbit",
                    headers={"Authorization": "Bearer " + client.access_token},
                )
            response.raise_for_status()
            value = response.json()
            if value["status"] != "current":
                raise ValueError("No current observation")
            observation = value["observation"]
            if not isinstance(observation["run_id"], str) or not observation["run_id"]:
                raise ValueError("Missing simulation run")
            sample = datetime.fromisoformat(observation["simulation_time"])
            if sample.tzinfo is None:
                raise ValueError("Missing simulation timezone")
            if self.queue.clients and self.queue.clients[0] is client:
                self.sample = sample.astimezone(timezone.utc)
                self.received = time.monotonic()
        except (httpx.HTTPError, ValueError, TypeError, KeyError):
            self.clear()
        self.queue.invalidate()

    async def run(self):
        async with httpx.AsyncClient(
            verify=self.queue.status.verify
            if hasattr(self.queue.status, "verify")
            else tls_context(),
            timeout=15,
            trust_env=False,
            follow_redirects=False,
        ) as http:
            try:
                while True:
                    self.changed()
                    self.wake.clear()
                    if (
                        self.queue.clients
                        and self.queue.authentication == "authenticated"
                        and getattr(self.queue.clients[0], "access_token", None)
                    ):
                        await self.poll(http)
                    else:
                        self.clear()
                    try:
                        await asyncio.wait_for(self.wake.wait(), timeout=60)
                    except TimeoutError:
                        pass
            finally:
                self.clear()
