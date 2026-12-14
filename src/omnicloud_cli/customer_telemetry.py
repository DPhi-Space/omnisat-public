"""Customer station catalogue and current communication-link views."""

import asyncio
import json
import math
import time

import httpx
from rich.live import Live
from rich.table import Table
from rich.text import Text

from omnicloud_cli.orbit import GroundTelemetryClient
from omnicloud_cli.presentation import resolve_console

LINK_LABELS = {
    "geo_isl": "GEO ISL",
    "sband_uplink": "S-band uplink",
    "xband_downlink": "X-band downlink",
}


def _is_number(value, minimum=None, maximum=None):
    return (
        type(value) in (int, float)
        and math.isfinite(value)
        and (minimum is None or value >= minimum)
        and (maximum is None or value <= maximum)
    )


def _is_text(value):
    return isinstance(value, str) and bool(value)


def _validate_stations(value):
    if value["status"] == "unavailable" and value["stations"] is None:
        return
    if (
        value["status"] != "available"
        or not _is_text(value["run_id"])
        or not isinstance(value["stations"], list)
    ):
        raise ValueError("invalid station catalogue")
    for station in value["stations"]:
        if (
            not _is_text(station["station_id"])
            or not _is_text(station["name"])
            or not _is_number(station["latitude_deg"], -90, 90)
            or not _is_number(station["longitude_deg"], -180, 180)
            or not _is_number(station["altitude_m"])
        ):
            raise ValueError("invalid station")
        capabilities = station["band_capabilities"]
        if capabilities is not None and (
            not isinstance(capabilities, list)
            or any(
                not _is_text(item["band"]) or not _is_text(item["direction"])
                for item in capabilities
            )
        ):
            raise ValueError("invalid band capabilities")


def _validate_links(value):
    for name in LINK_LABELS:
        link = value["links"][name]
        freshness = link["freshness"]
        if freshness not in ("current", "stale", "unavailable"):
            raise ValueError("invalid link freshness")
        if freshness == "current":
            if type(link["available"]) is not bool:
                raise ValueError("missing availability")
        elif link["available"] is not None:
            raise ValueError("availability without current evidence")
        station = link["active_station_id"]
        if station is not None and (
            not _is_text(station)
            or name == "geo_isl"
            or link["available"] is not True
            or not _is_text(value["run_id"])
        ):
            raise ValueError("station without current radio evidence")
        for key in ("observed_at", "simulation_time"):
            if link[key] is not None and not _is_text(link[key]):
                raise ValueError("invalid observation time")
        if freshness == "unavailable":
            if any(
                link[key] is not None
                for key in ("observed_at", "simulation_time", "age_seconds")
            ):
                raise ValueError("unexpected unavailable observation")
        elif not _is_text(link["observed_at"]) or not _is_number(
            link["age_seconds"], 0
        ):
            raise ValueError("missing observation time or age")


class CustomerTelemetryClient(GroundTelemetryClient):
    def __init__(self, http, endpoint, tenant, client_id, *, resource):
        super().__init__(http, endpoint, tenant, client_id)
        self.resource = resource
        self.feature = (
            "station catalogues" if resource == "stations" else "link observations"
        )
        self.invalid_response = f"GSM returned invalid {self.feature}."

    def validate(self, value):
        if not isinstance(value, dict) or (
            value["run_id"] is not None and not _is_text(value["run_id"])
        ):
            raise ValueError("invalid run identity")
        if self.resource == "stations":
            _validate_stations(value)
        else:
            _validate_links(value)
        # Validate additional fields too, so they can pass through as strict JSON.
        json.dumps(value, allow_nan=False)


def customer_table(resource, value):
    title = (
        "Simulated ground stations" if resource == "stations" else "Communication links"
    )
    table = Table(
        title=Text(f"{title} · {value['run_id']}" if value["run_id"] else title)
    )
    if resource == "stations":
        for heading in ("Station", "Latitude", "Longitude", "Altitude", "Bands"):
            table.add_column(heading)
        stations = value["stations"]
        if not stations:
            table.add_row(
                "Catalogue unavailable"
                if stations is None
                else "No stations configured"
            )
        for station in stations or ():
            capabilities = station["band_capabilities"]
            bands = (
                "Unknown"
                if capabilities is None
                else ", ".join(
                    f"{item['band']} ({item['direction']})" for item in capabilities
                )
                or "None"
            )
            table.add_row(
                Text(station["name"]),
                f"{station['latitude_deg']:.4f}°",
                f"{station['longitude_deg']:.4f}°",
                f"{station['altitude_m']:g} m",
                Text(bands),
            )
    else:
        for heading in ("Link", "Availability", "Evidence", "Station", "Age"):
            table.add_column(heading)
        for name, label in LINK_LABELS.items():
            link = value["links"][name]
            available = link["available"]
            age = link["age_seconds"]
            table.add_row(
                label,
                "Unknown" if available is None else "Up" if available else "Down",
                link["freshness"].capitalize(),
                Text(link["active_station_id"] or "—"),
                "—" if age is None else f"{age:.1f} s",
            )
    return table


def _lost_links(latest, elapsed):
    unknown = {
        "freshness": "unavailable",
        "available": None,
        "observed_at": None,
        "age_seconds": None,
        "simulation_time": None,
        "active_station_id": None,
    }
    links = {}
    for name in LINK_LABELS:
        last = latest["links"][name] if latest is not None else unknown
        if last["freshness"] == "unavailable":
            links[name] = unknown.copy()
        else:
            links[name] = {
                **last,
                "freshness": "stale",
                "available": None,
                "active_station_id": None,
                "age_seconds": last["age_seconds"] + elapsed,
            }
    return {"run_id": latest["run_id"] if latest is not None else None, "links": links}


def customer_reader(client, *, watch):
    latest = None
    received = 0.0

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
            return _lost_links(latest, max(0.0, time.monotonic() - received))
        latest, received = value, time.monotonic()
        return value

    return read


async def customer_view(client, *, watch, as_json, console):
    read = customer_reader(client, watch=watch)
    if watch and not as_json:
        with Live(console=resolve_console(console), auto_refresh=False) as live:
            while True:
                live.update(customer_table(client.resource, await read()), refresh=True)
                await asyncio.sleep(1)
    else:
        while True:
            value = await read()
            if as_json:
                print(json.dumps(value, allow_nan=False), flush=True)
            else:
                console.print(customer_table(client.resource, value))
            if not watch:
                return
            await asyncio.sleep(1)
