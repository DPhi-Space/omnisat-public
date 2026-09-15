import json
import os
import socket
import urllib.parse
import urllib.request
from pathlib import Path

GATEWAY_HOST = "api.dphi.space"
OUTPUT = Path("/data/results/telemetry-query.json")


def configure_gateway() -> str:
    cluster_ip = os.getenv("OMNISAT_GATEWAY_CLUSTER_IP")
    if not cluster_ip:
        return f"https://{GATEWAY_HOST}"

    system_getaddrinfo = socket.getaddrinfo

    def resolve_gateway(host: str, port: int, *args: object, **kwargs: object):
        if host == GATEWAY_HOST:
            host = cluster_ip
        return system_getaddrinfo(host, port, *args, **kwargs)

    socket.getaddrinfo = resolve_gateway
    return f"https://{GATEWAY_HOST}:10443"


GATEWAY = configure_gateway()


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
    result = {
        "metricQuery": 'telemetry_value{name="obc.satellite.eps.status.battery_percent"}',
        "metrics": telemetry_query(
            "metrics",
            'telemetry_value{name="obc.satellite.eps.status.battery_percent"}',
            token,
        ),
        "logQuery": '{service="customer-controller"}',
        "logs": telemetry_query(
            "logs",
            '{service="customer-controller"}',
            token,
            limit="20",
        ),
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(result, indent=2) + "\n")
    print(f"Wrote historical telemetry results to {OUTPUT}")


if __name__ == "__main__":
    main()
