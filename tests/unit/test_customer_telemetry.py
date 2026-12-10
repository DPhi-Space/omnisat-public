import asyncio
import json
import signal
from types import SimpleNamespace

import httpx
import pytest
from rich.console import Console

from omnicloud_cli import command_line as cli
from omnicloud_cli.customer_telemetry import (
    CustomerTelemetryClient,
    customer_table,
    customer_view,
)


def stations():
    return {
        "run_id": "run-1",
        "status": "available",
        "stations": [
            {
                "station_id": "alpha",
                "name": "Alpha [site]",
                "latitude_deg": 47.2,
                "longitude_deg": 8.2,
                "altitude_m": 450,
                "band_capabilities": None,
            }
        ],
    }


def links(run="run-1"):
    radio = {
        "freshness": "current",
        "available": True,
        "observed_at": "2026-12-10T12:00:01+00:00",
        "age_seconds": 0.5,
        "simulation_time": "2026-12-10T12:00:00+00:00",
        "active_station_id": "alpha",
    }
    return {
        "run_id": run,
        "links": {
            "geo_isl": {
                **radio,
                "available": False,
                "simulation_time": None,
                "active_station_id": None,
            },
            "sband_uplink": radio,
            "xband_downlink": dict.fromkeys(radio) | {"freshness": "unavailable"},
        },
    }


class Auth:
    def __init__(self):
        self.tokens = SimpleNamespace(access_token="first")
        self.refreshes = []

    async def refresh(self, *, client_id):
        self.refreshes.append(client_id)
        self.tokens.access_token = "refreshed"


@pytest.mark.parametrize(
    ("resource", "payload"), [("stations", stations()), ("links", links())]
)
async def test_ground_reads_refresh_and_retain_the_wire_payload(
    resource, payload, capsys
):
    seen = []

    def upstream(request):
        assert request.url.path == f"/gsm/telemetry/{resource}"
        seen.append(request.headers["Authorization"])
        if len(seen) == 1:
            return httpx.Response(401)
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as http:
        client = CustomerTelemetryClient(
            http, "https://ground.test", "tenant", "cli", resource=resource
        )
        client.auth = Auth()
        await customer_view(client, watch=False, as_json=True, console=None)
        assert client.auth.refreshes == ["cli"]
    assert seen == ["Bearer first", "Bearer refreshed"]
    assert json.loads(capsys.readouterr().out) == payload


@pytest.mark.parametrize("status_code", [404, 405])
async def test_older_gsm_reports_missing_feature(status_code):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(status_code))
    ) as http:
        client = CustomerTelemetryClient(
            http, "https://ground.test", "tenant", "cli", resource="links"
        )
        client.auth = Auth()
        with pytest.raises(RuntimeError, match="does not support link observations"):
            await client.snapshot()


async def test_rejects_active_station_without_fresh_evidence():
    payload = links()
    payload["links"]["sband_uplink"].update(freshness="stale", available=None)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload))
    ) as http:
        client = CustomerTelemetryClient(
            http, "https://ground.test", "tenant", "cli", resource="links"
        )
        client.auth = Auth()
        with pytest.raises(RuntimeError, match="invalid link observations"):
            await client.snapshot()


async def test_watch_clears_link_associations_and_recovers_on_new_run(
    monkeypatch, capsys
):
    results = iter([None, links(), None, links("run-2")])

    async def snapshot():
        try:
            item = next(results)
        except StopIteration:
            raise asyncio.CancelledError from None
        if item is None:
            raise httpx.ConnectError("fixture disconnected")
        return item

    async def sleep(seconds):
        assert seconds == 1

    monkeypatch.setattr("omnicloud_cli.customer_telemetry.asyncio.sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        await customer_view(
            SimpleNamespace(snapshot=snapshot), watch=True, as_json=True, console=None
        )

    before, first, gap, recovered = map(
        json.loads, capsys.readouterr().out.splitlines()
    )
    assert before["run_id"] is None
    assert before["links"]["geo_isl"]["freshness"] == "unavailable"
    assert first == links()
    assert gap["links"]["sband_uplink"]["freshness"] == "stale"
    assert gap["links"]["geo_isl"]["available"] is None
    assert gap["links"]["sband_uplink"]["active_station_id"] is None
    assert gap["links"]["xband_downlink"]["freshness"] == "unavailable"
    assert recovered == links("run-2")


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (
            {"run_id": "run", "status": "available", "stations": []},
            "No stations configured",
        ),
        (
            {"run_id": "run", "status": "unavailable", "stations": None},
            "Catalogue unavailable",
        ),
        (stations(), "Unknown"),
    ],
)
def test_station_table_distinguishes_empty_unavailable_and_unknown_bands(
    payload, expected
):
    console = Console(record=True, width=120)
    console.print(customer_table("stations", payload))
    assert expected in console.export_text()


async def test_link_watch_uses_signal_handling_and_exits_cleanly(monkeypatch):
    from omnicloud_cli import customer_telemetry

    async def view(client, *, watch, as_json, console):
        assert client.resource == "links"
        assert watch and as_json
        signal.getsignal(signal.SIGINT)(signal.SIGINT, None)
        await asyncio.sleep(0)

    monkeypatch.setattr(customer_telemetry, "customer_view", view)
    previous = signal.getsignal(signal.SIGINT)
    command = cli._command_parser().parse_args(
        ["telemetry", "links", "--watch", "--json"]
    )
    options = SimpleNamespace(gsm_url="https://ground.test", tenant="tenant")
    assert await cli._run_telemetry(options, command, authenticator=Auth()) == 0
    assert signal.getsignal(signal.SIGINT) is previous


def test_station_parser_is_snapshot_only_and_keeps_global_json():
    args = cli._parser().parse_args(["--json", "telemetry", "stations"])
    assert args.json and not args.watch
    with pytest.raises(SystemExit):
        cli._command_parser().parse_args(["telemetry", "stations", "--watch"])
