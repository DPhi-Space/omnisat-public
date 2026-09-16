import json
import os
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path

GATEWAY = "https://api.dphi.space"
OUTPUT = Path("/data/results/telemetry-query.json")


def request_json(
    url: str,
    *,
    method: str = "GET",
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> object:
    request = urllib.request.Request(
        url, data=data, headers=headers or {}, method=method
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def workload_token() -> str:
    form = urllib.parse.urlencode(
        {
            "grant_type": "client_credentials",
            "client_id": os.environ["OMNISAT_CLIENT_ID"],
            "client_secret": os.environ["OMNISAT_CLIENT_SECRET"],
        }
    ).encode()
    response = request_json(
        os.environ["OMNISAT_TOKEN_URL"],
        method="POST",
        data=form,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    if not isinstance(response, dict) or not isinstance(
        response.get("access_token"), str
    ):
        raise RuntimeError("token endpoint returned no access_token")
    return response["access_token"]


def telemetry_query(path: str, query: str, token: str, **parameters: str) -> object:
    encoded = urllib.parse.urlencode({"query": query, **parameters})
    return request_json(
        f"{GATEWAY}/telemetry/api/v1/telemetry/{path}?{encoded}",
        headers={"Authorization": f"Bearer {token}"},
    )


def main() -> None:
    token = workload_token()
    log_end = datetime.now(UTC)
    log_start = log_end - timedelta(minutes=15)
    result = {
        "metricQuery": 'telemetry_value{name="obc.satellite.eps.status.battery_percent"}',
        "metrics": telemetry_query(
            "metrics",
            'telemetry_value{name="obc.satellite.eps.status.battery_percent"}',
            token,
        ),
        "logQuery": '{service="customer-controller"}',
        "logStart": log_start.isoformat(),
        "logEnd": log_end.isoformat(),
        "logs": telemetry_query(
            "logs/range",
            '{service="customer-controller"}',
            token,
            start=str(int(log_start.timestamp())),
            end=str(int(log_end.timestamp())),
            limit="20",
        ),
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(result, indent=2) + "\n")
    print(f"Wrote historical telemetry results to {OUTPUT}")


if __name__ == "__main__":
    main()
