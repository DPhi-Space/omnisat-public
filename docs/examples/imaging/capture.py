import base64
import json
import os
import queue
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

GATEWAY = "https://api.dphi.space"
CALLBACK_PORT = 8080
MAX_CALLBACK_BYTES = 100 * 1024 * 1024
WAIT_HEARTBEAT_SECONDS = 30
OUTPUT_DIRECTORY = Path("/data/results/imaging")
CAPTURED: queue.Queue[dict[str, object]] = queue.Queue(maxsize=1)


def log(phase: str, **fields: object) -> None:
    details = " ".join(
        f"{name}={json.dumps(value, ensure_ascii=True)}"
        for name, value in fields.items()
    )
    print(f"phase={phase}{' ' + details if details else ''}", flush=True)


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
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        body = exc.read(2048).decode(errors="replace")
        detail = " ".join(body.split()) or exc.reason
        raise RuntimeError(
            f"{method} request returned HTTP {exc.code}: {detail}"
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"{method} request failed: {exc.reason}") from exc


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
            log("callback-rejected", reason="unexpected-path", path=self.path)
            self.send_error(404)
            return

        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > MAX_CALLBACK_BYTES:
            log("callback-rejected", reason="invalid-size", content_length=length)
            self.send_error(413)
            return

        try:
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError("capture payload must be an object")
            CAPTURED.put_nowait(payload)
        except (json.JSONDecodeError, ValueError):
            log("callback-rejected", reason="invalid-json")
            self.send_error(400)
            return
        except queue.Full:
            log("callback-rejected", reason="capture-already-received")
            self.send_error(409)
            return

        log(
            "callback-received",
            provider=payload.get("provider"),
            image_name=payload.get("image_name"),
            image_size_bytes=payload.get("image_size_bytes"),
        )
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
    log(
        "capture-saved",
        image_bytes=len(image),
        image_path=str(OUTPUT_DIRECTORY / "capture.jpg"),
        metadata_path=str(OUTPUT_DIRECTORY / "capture.json"),
    )


def wait_for_capture(
    capture_timeout: float, headers: dict[str, str]
) -> dict[str, object]:
    started = time.monotonic()
    deadline = started + capture_timeout
    log("callback-wait-started", timeout_seconds=capture_timeout)

    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError("capture callback timed out")

        try:
            return CAPTURED.get(timeout=min(WAIT_HEARTBEAT_SECONDS, remaining))
        except queue.Empty:
            elapsed = time.monotonic() - started
            log(
                "callback-wait",
                elapsed_seconds=round(elapsed),
                remaining_seconds=max(0, round(deadline - time.monotonic())),
            )

            try:
                status = request_json(
                    f"{GATEWAY}/camera/api/v1/status", headers=headers
                )
                if not isinstance(status, dict):
                    log("camera-status", response="unexpected")
                    continue
                task = status.get("current_image_task")
                task_name = task.get("name") if isinstance(task, dict) else None
                log(
                    "camera-status",
                    state=status.get("state"),
                    current_image_task=task_name,
                    captured_images_count=status.get("captured_images_count"),
                    observed_at=status.get("observed_at"),
                )
            except Exception as exc:
                log(
                    "camera-status-error",
                    error_type=type(exc).__name__,
                    error=str(exc),
                )


def main() -> None:
    tenant_id = os.environ["TENANT_ID"]
    target_name = os.getenv("TARGET_NAME", "lausanne")
    target_lat = float(os.getenv("TARGET_LAT", "46.5197"))
    target_lon = float(os.getenv("TARGET_LON", "6.6323"))
    horizon = float(os.getenv("ACCESS_HORIZON_SECONDS", "86400"))
    capture_timeout = float(os.getenv("CAPTURE_TIMEOUT_SECONDS", "86400"))
    callback_url = (
        f"http://imaging-callback.{tenant_id}.svc.dphi.space:{CALLBACK_PORT}/capture"
    )

    log(
        "start",
        target=target_name,
        target_lat=target_lat,
        target_lon=target_lon,
        access_horizon_seconds=horizon,
        capture_timeout_seconds=capture_timeout,
    )

    server = ThreadingHTTPServer(("0.0.0.0", CALLBACK_PORT), CaptureHandler)
    server.daemon_threads = True
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    log("callback-server-started", port=CALLBACK_PORT, callback_url=callback_url)

    try:
        log("token-request")
        token = workload_token()
        log("token-ready")
        headers = {"Authorization": f"Bearer {token}"}
        log("access-plan-request")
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
        target_windows = windows[target_name]
        log(
            "access-plan-ready",
            target=target_name,
            window_count=(
                len(target_windows) if isinstance(target_windows, list) else None
            ),
            output_path=str(OUTPUT_DIRECTORY / "access-plan.json"),
        )

        log("camera-idle-request")
        request_json(
            f"{GATEWAY}/camera/api/v1/command",
            method="POST",
            payload={"command": "idle"},
            headers=headers,
        )
        log("camera-idle-ready")
        log("capture-request", target=target_name, callback_url=callback_url)
        request_json(
            f"{GATEWAY}/camera/api/v1/command",
            method="POST",
            payload={
                "command": "capture_image",
                "image_name": target_name,
                "target_lon": target_lon,
                "target_lat": target_lat,
                "max_error_deg": 0.1,
                "callback_url": callback_url,
            },
            headers=headers,
        )
        log("capture-request-accepted", target=target_name)
        capture = wait_for_capture(capture_timeout, headers)
        save_capture(capture)
        log("complete", output_directory=str(OUTPUT_DIRECTORY))
    except Exception as exc:
        log("failed", error_type=type(exc).__name__, error=str(exc))
        raise
    finally:
        server.shutdown()
        server.server_close()
        log("callback-server-stopped")


if __name__ == "__main__":
    main()
