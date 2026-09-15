import base64
import json
import os
import queue
import socket
import threading
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

GATEWAY_HOST = "api.dphi.space"
CALLBACK_PORT = 8080
MAX_CALLBACK_BYTES = 100 * 1024 * 1024
OUTPUT_DIRECTORY = Path("/data/results/imaging")
CAPTURED: queue.Queue[dict[str, object]] = queue.Queue(maxsize=1)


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
    payload: object | None = None,
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> object:
    request_headers = dict(headers or {})
    if payload is not None:
        data = json.dumps(payload).encode()
        request_headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        url,
        data=data,
        headers=request_headers,
        method=method,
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


class CaptureHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        if self.path != "/capture":
            self.send_error(404)
            return

        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > MAX_CALLBACK_BYTES:
            self.send_error(413)
            return

        try:
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError("capture payload must be an object")
            CAPTURED.put_nowait(payload)
        except (json.JSONDecodeError, ValueError):
            self.send_error(400)
            return
        except queue.Full:
            self.send_error(409)
            return

        self.send_response(204)
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        return


def save_capture(payload: dict[str, object]) -> None:
    encoded = payload.get("image_content_base64")
    if not isinstance(encoded, str):
        raise RuntimeError("callback contained no image_content_base64")

    image = base64.b64decode(encoded, validate=True)
    metadata = {
        key: value for key, value in payload.items() if key != "image_content_base64"
    }
    OUTPUT_DIRECTORY.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIRECTORY / "capture.jpg").write_bytes(image)
    (OUTPUT_DIRECTORY / "capture.json").write_text(
        json.dumps(metadata, indent=2) + "\n"
    )


def main() -> None:
    tenant_id = os.environ["TENANT_ID"]
    target_name = os.getenv("TARGET_NAME", "lausanne")
    target_lat = float(os.getenv("TARGET_LAT", "46.5197"))
    target_lon = float(os.getenv("TARGET_LON", "6.6323"))
    horizon = float(os.getenv("ACCESS_HORIZON_SECONDS", "86400"))
    capture_timeout = float(os.getenv("CAPTURE_TIMEOUT_SECONDS", "86400"))

    server = ThreadingHTTPServer(("0.0.0.0", CALLBACK_PORT), CaptureHandler)
    server.daemon_threads = True
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    try:
        token = workload_token()
        headers = {"Authorization": f"Bearer {token}"}
        access = request_json(
            f"{GATEWAY}/camera/api/v1/access",
            method="POST",
            payload={
                "targets": [
                    {"name": target_name, "lat": target_lat, "lon": target_lon}
                ],
                "horizon_s": horizon,
            },
            headers=headers,
        )
        OUTPUT_DIRECTORY.mkdir(parents=True, exist_ok=True)
        (OUTPUT_DIRECTORY / "access-plan.json").write_text(
            json.dumps(access, indent=2) + "\n"
        )
        windows = access.get("windows") if isinstance(access, dict) else None
        if not isinstance(windows, dict) or not windows.get(target_name):
            raise RuntimeError(f"no access window found for {target_name}")

        request_json(
            f"{GATEWAY}/camera/api/v1/command",
            method="POST",
            payload={"command": "idle"},
            headers=headers,
        )
        request_json(
            f"{GATEWAY}/camera/api/v1/command",
            method="POST",
            payload={
                "command": "capture_image",
                "image_name": target_name,
                "target_lon": target_lon,
                "target_lat": target_lat,
                "max_error_deg": 0.1,
                "callback_url": (
                    f"http://imaging-callback.{tenant_id}.svc.dphi.space:"
                    f"{CALLBACK_PORT}/capture"
                ),
            },
            headers=headers,
        )
        print(f"Capture requested for {target_name}; waiting for callback")
        try:
            capture = CAPTURED.get(timeout=capture_timeout)
        except queue.Empty as exc:
            raise RuntimeError("capture callback timed out") from exc
        save_capture(capture)
        print(f"Wrote capture results to {OUTPUT_DIRECTORY}")
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
