import json
import os
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path

GATEWAY = "https://api.dphi.space"
OUTPUT = Path("/data/results/telemetry-query.json")
METRIC_QUERY = 'telemetry_value{name="obc.satellite.orientation.roll"}'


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
    end = datetime.now(UTC).replace(microsecond=0)
    metric_start = end - timedelta(minutes=2)
    log_start = end - timedelta(minutes=15)
    result = {
        "metricQuery": METRIC_QUERY,
        "metricStart": metric_start.isoformat(),
        "metricEnd": end.isoformat(),
        "metrics": telemetry_query(
            "metrics/range",
            METRIC_QUERY,
            token,
            start=str(int(metric_start.timestamp())),
            end=str(int(end.timestamp())),
            step="5s",
        ),
        "logQuery": '{service="customer-controller"}',
        "logStart": log_start.isoformat(),
        "logEnd": end.isoformat(),
        "logs": telemetry_query(
            "logs/range",
            '{service="customer-controller"}',
            token,
            start=str(int(log_start.timestamp())),
            end=str(int(end.timestamp())),
            limit="20",
        ),
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(result, indent=2) + "\n")
    print(f"Wrote historical telemetry results to {OUTPUT}")


if __name__ == "__main__":
    main()
