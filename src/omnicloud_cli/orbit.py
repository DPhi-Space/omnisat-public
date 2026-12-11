"""Authenticated ground telemetry and orbital views."""

import asyncio
import copy
import json
import math
import time

import httpx
from rich.live import Live
from rich.table import Table

from omnicloud_cli.keycloak_auth import KeycloakAuthenticator
from omnicloud_cli.presentation import resolve_console


class OrbitalUnavailable(RuntimeError):
    pass


class TelemetryUnsupported(OrbitalUnavailable):
    pass


class GroundTelemetryClient:
    resource = "orbit"
    feature = "orbital telemetry"
    invalid_response = "GSM returned an invalid orbital observation."
    request_timeout = None

    def __init__(self, http, endpoint, tenant, client_id="customer-cli"):
        self.http = http
        self.endpoint = endpoint.rstrip("/")
        self.client_id = client_id
        self.auth = KeycloakAuthenticator(
            http, token_url=self.endpoint + "/gsm/auth/token", tenant_id=tenant
        )

    async def login(self, username, password):
        try:
            await self.auth.password_grant(
                username=username, password=password, client_id=self.client_id
            )
        except httpx.HTTPStatusError as error:
            self.check_support(error.response, authentication=True)
            raise

    def check_support(self, response, *, authentication=False):
        if response.status_code in (404, 405):
            raise TelemetryUnsupported(
                f"This GSM does not support {self.feature}. Ask the operator to upgrade it."
            )
        if response.status_code == 503:
            try:
                detail = response.json().get("detail", "")
            except (ValueError, AttributeError):
                detail = ""
            if (
                authentication
                or detail == "Ground orbital authentication is not configured"
            ):
                raise OrbitalUnavailable(
                    "GSM ground authentication is unavailable. Ask the operator to configure "
                    "the ground token endpoint and orbital JWT verifier."
                )

    async def snapshot(self):
        for attempt in range(2):
            timeout = (
                {}
                if self.request_timeout is None
                else {"timeout": self.request_timeout}
            )
            response = await self.http.get(
                f"{self.endpoint}/gsm/telemetry/{self.resource}",
                headers={
                    "Authorization": "Bearer " + self.auth.tokens.access_token,
                    "Accept": "application/json",
                },
                **timeout,
            )
            self.check_support(response)
            if response.status_code == 401 and attempt == 0:
                coordinated = getattr(self.auth, "_coordinated_refresh", None)
                if coordinated is not None:
                    await coordinated(
                        response.request.headers["Authorization"].removeprefix(
                            "Bearer "
                        )
                    )
                else:
                    await self.auth.refresh(client_id=self.client_id)
                continue
            response.raise_for_status()
            try:
                value = response.json()
                self.validate(value)
            except (ValueError, KeyError, TypeError, OverflowError):
                raise RuntimeError(self.invalid_response) from None
            return value


class OrbitClient(GroundTelemetryClient):
    @staticmethod
    def validate(value):
        validate_snapshot(value)


def validate_snapshot(value):
    if not isinstance(value, dict) or value.get("status") not in {
        "current",
        "stale",
        "unavailable",
    }:
        raise ValueError("invalid status")
    observation = value.get("observation")
    if value["status"] == "unavailable":
        if observation is not None:
            raise ValueError("unavailable observation")
        return
    age = value["age_seconds"]
    if type(age) not in (int, float) or not math.isfinite(age) or age < 0:
        raise ValueError("invalid age")
    for name in ("run_id", "simulation_time", "frame"):
        if not isinstance(observation[name], str) or not observation[name]:
            raise ValueError("missing observation identity")
    for name in ("latitude_deg", "longitude_deg", "altitude_km"):
        number = observation[name]
        if type(number) not in (int, float) or not math.isfinite(number):
            raise ValueError("invalid ground position")
    for name in ("position_km", "velocity_km_s"):
        for axis in "xyz":
            number = observation[name][axis]
            if type(number) not in (int, float) or not math.isfinite(number):
                raise ValueError("invalid orbital vector")


def orbital_table(value):
    status = value["status"]
    table = Table(
        title=f"Simulated orbital state — {status.upper()}",
        title_style="green" if status == "current" else "bold yellow",
    )
    table.add_column("Field")
    table.add_column("Value")
    observation = value.get("observation")
    if observation is None:
        table.add_row(
            "Observation", "Unavailable; waiting for a complete orbital observation"
        )
    else:
        table.add_row("Simulation time (UTC)", observation["simulation_time"])
        table.add_row("Run", observation["run_id"])
        table.add_row("Receipt age (wall seconds)", f"{value['age_seconds']:.1f}")
        table.add_row("Vector frame", observation["frame"])
        for label, key, unit in (
            ("Position", "position_km", "km"),
            ("Velocity", "velocity_km_s", "km/s"),
        ):
            vector = observation[key]
            table.add_row(
                label, ", ".join(f"{a}={vector[a]:.6f}" for a in "xyz") + " " + unit
            )
        for label, key, unit in (
            ("Latitude", "latitude_deg", "deg"),
            ("Longitude", "longitude_deg", "deg"),
            ("Altitude", "altitude_km", "km"),
        ):
            table.add_row(label, f"{observation[key]:.6f} {unit}")
    if value.get("error"):
        table.add_row("Feed", value["error"])
    return table


def orbital_reader(client, *, watch):
    """Read orbital snapshots, preserving stale evidence in watch mode."""
    latest = None
    received = None

    async def read():
        nonlocal latest, received
        try:
            value = await client.snapshot()
        except httpx.HTTPError as error:
            if not watch or (
                isinstance(error, httpx.HTTPStatusError)
                and error.response.status_code < 500
            ):
                raise
            value = (
                copy.deepcopy(latest)
                if latest
                else {
                    "status": "unavailable",
                    "observation": None,
                    "age_seconds": None,
                }
            )
            if value.get("observation") is not None:
                value["status"] = "stale"
                value["age_seconds"] += max(0, time.monotonic() - received)
            value["error"] = "GSM unreachable; live orbital updates unavailable"
            return value
        latest, received = copy.deepcopy(value), time.monotonic()
        return value

    return read


async def orbital_view(client, *, watch, as_json, console):
    read = orbital_reader(client, watch=watch)
    if not watch or as_json:
        while True:
            value = await read()
            if as_json:
                print(json.dumps(value, allow_nan=False), flush=True)
            else:
                console.print(orbital_table(value))
            if not watch:
                return
            await asyncio.sleep(1)
    else:
        with Live(console=resolve_console(console), auto_refresh=False) as live:
            while True:
                live.update(orbital_table(await read()), refresh=True)
                await asyncio.sleep(1)
