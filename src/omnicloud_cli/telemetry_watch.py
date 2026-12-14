"""Multiplex the existing orbit and link readers into a JSON lines stream."""

import asyncio
import json

import httpx

from omnicloud_cli.customer_telemetry import CustomerTelemetryClient, customer_reader
from omnicloud_cli.keycloak_auth import AuthenticationError
from omnicloud_cli.orbit import OrbitClient, TelemetryUnsupported, orbital_reader


class TelemetryWatch:
    def __init__(self, http, endpoint, tenant, client_id):
        self.orbit = OrbitClient(http, endpoint, tenant, client_id)
        self.links = CustomerTelemetryClient(
            http, endpoint, tenant, client_id, resource="links"
        )
        self.links.request_timeout = min(5, http.timeout.read or 5)
        self.auth = None
        self.client_id = client_id
        self.refresh_lock = asyncio.Lock()

    @property
    def tokens(self):
        return self.auth.tokens

    async def _coordinated_refresh(self, rejected_token):
        async with self.refresh_lock:
            if self.auth.tokens.access_token == rejected_token:
                await self.auth.refresh(client_id=self.client_id)

    async def run(self):
        self.orbit.auth = self
        self.links.auth = self
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(_poll("orbit", orbital_reader(self.orbit, watch=True)))
            tasks.create_task(_poll("links", customer_reader(self.links, watch=True)))


async def _poll(resource, read):
    while True:
        try:
            snapshot = await read()
        except TelemetryUnsupported as error:
            _emit(resource, error={"code": "unsupported", "message": str(error)})
            return
        except AuthenticationError:
            _emit(
                resource,
                error={
                    "code": "signin",
                    "message": "Public sign-in expired. Sign in again.",
                },
            )
            return
        except (httpx.HTTPStatusError, RuntimeError):
            _emit(
                resource,
                error={
                    "code": "unavailable",
                    "message": "GSM rejected the telemetry request or returned an invalid response.",
                },
            )
        else:
            _emit(resource, snapshot=snapshot)
        await asyncio.sleep(1)


def _emit(resource, **record):
    print(json.dumps({"resource": resource, **record}, allow_nan=False), flush=True)


async def watch_view(client, *, watch, as_json, console):
    await client.run()
