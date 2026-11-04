"""Local results dashboard for the CONOPS imaging example.

Run this on your computer before submitting the workload. It listens for the relay
webhook and opens a page that shows each artifact as it arrives:

    python docs/examples/conops-imaging/dashboard.py

The workload runs inside OmniCloud and cannot open a connection to this machine.
Phase 7 submits the capture, segmentation, description and pass record to relay
downlink with DOWNLINK_CALLBACK_URL set to a public HTTPS address that forwards
to http://<host>:<port>/webhook. The satellite on-board computer posts each
artifact here as JSON {"name", "content"}, where content is the base64 file bytes.
"""

import argparse
import base64
import binascii
import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

WEBHOOK_PATH = "/webhook"
RESULTS_PATH = "/api/results"
MAX_WEBHOOK_BYTES = 100 * 1024 * 1024

_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>CONOPS imaging results</title>
  <style>
    :root {
      color-scheme: dark;
      --bg: #121418;
      --panel: #1c2128;
      --line: #30363d;
      --text: #e6edf3;
      --muted: #8b949e;
      --accent: #58a6ff;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font: 16px/1.5 "Segoe UI", system-ui, sans-serif;
      background: var(--bg);
      color: var(--text);
    }
    main { max-width: 1100px; margin: 0 auto; padding: 28px 20px 48px; }
    h1 { font-size: 1.6rem; font-weight: 600; margin: 0 0 4px; }
    h2 { font-size: 1rem; font-weight: 600; margin: 0 0 12px; }
    p { margin: 0; }
    .status { color: var(--muted); margin-bottom: 24px; }
    .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
    .panel {
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 10px;
      padding: 16px;
      margin-bottom: 16px;
    }
    .frame {
      min-height: 220px;
      display: grid;
      place-items: center;
      background: #0d1117;
      border-radius: 8px;
      overflow: hidden;
    }
    img { width: 100%; height: auto; display: block; }
    .empty { color: var(--muted); padding: 24px; text-align: center; }
    pre {
      white-space: pre-wrap;
      margin: 0;
      font: 0.95rem/1.5 ui-monospace, monospace;
    }
    dl { display: grid; grid-template-columns: 9rem 1fr; gap: 6px 12px; margin: 0; }
    dt { color: var(--muted); }
    dd { margin: 0; }
    @media (max-width: 800px) {
      .grid { grid-template-columns: 1fr; }
    }
  </style>
</head>
<body>
  <main>
    <h1>CONOPS imaging results</h1>
    <p class="status" id="status">Waiting for the relay to deliver results.</p>
    <div class="grid">
      <section class="panel">
        <h2>Captured image</h2>
        <div class="frame" id="captured"><p class="empty">Not delivered yet</p></div>
      </section>
      <section class="panel">
        <h2>Segmented image</h2>
        <div class="frame" id="segmented"><p class="empty">Not delivered yet</p></div>
      </section>
    </div>
    <section class="panel">
      <h2>Description</h2>
      <pre id="description">Not delivered yet</pre>
    </section>
    <section class="panel">
      <h2>Pass report</h2>
      <div id="pass">Not delivered yet</div>
    </section>
  </main>
  <script>
    const status = document.getElementById("status");
    const description = document.getElementById("description");
    const passReport = document.getElementById("pass");

    function showImage(id, src) {
      const frame = document.getElementById(id);
      frame.replaceChildren();
      if (!src) {
        const note = document.createElement("p");
        note.className = "empty";
        note.textContent = "Not delivered yet";
        frame.appendChild(note);
        return;
      }
      const image = document.createElement("img");
      image.alt = id;
      image.src = src;
      frame.appendChild(image);
    }

    function showPass(value) {
      passReport.replaceChildren();
      if (value == null || value === "") {
        passReport.textContent = "Not delivered yet";
        return;
      }
      if (typeof value !== "object") {
        const text = document.createElement("pre");
        text.textContent = String(value);
        passReport.appendChild(text);
        return;
      }
      const coordinates = value.coordinates || {};
      const rows = [
        ["Target", value.target],
        ["Latitude", coordinates.latitude_deg],
        ["Longitude", coordinates.longitude_deg],
        ["Session Start", value.start],
        ["Session End", value.end],
        ["Capture Duration (s)", value.duration_s],
      ];
      const list = document.createElement("dl");
      for (const [label, item] of rows) {
        const term = document.createElement("dt");
        term.textContent = label;
        const detail = document.createElement("dd");
        detail.textContent = item == null ? "" : String(item);
        list.append(term, detail);
      }
      passReport.appendChild(list);
    }

    async function refresh() {
      const response = await fetch("/api/results", { cache: "no-store" });
      const body = await response.json();
      const received = body.received || [];
      status.textContent = received.length
        ? "Received " + received.join(", ") + "."
        : "Waiting for the relay to deliver results.";
      showImage("captured", body.captured_image);
      showImage("segmented", body.segmented_image);
      description.textContent = body.description == null
        ? "Not delivered yet"
        : body.description;
      showPass(body.pass_report);
    }

    refresh();
    setInterval(refresh, 2000);
  </script>
</body>
</html>
"""


def artifact_kind(name: str) -> str | None:
    """Which dashboard panel a relay message name belongs to.

    The suffix is matched from the longest one, so a name ending in `-segmented`
    is the segmentation and not the capture.
    """
    for kind, suffix in (
        ("segmented", "-segmented"),
        ("description", "-report"),
        ("pass_report", "-pass"),
        ("captured", "-capture"),
    ):
        if name.endswith(suffix):
            return kind
    return None


def _media_type(content: bytes) -> str:
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    return "application/octet-stream"


class ResultStore:
    """The latest capture, segmentation, description and pass record."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._parts: dict[str, Any] = {}

    def ingest(self, payload: Any) -> tuple[int, str]:
        """Store one webhook body. Returns the HTTP status and a log reason."""
        if not isinstance(payload, dict):
            return 400, "payload must be a JSON object"
        name = payload.get("name")
        content = payload.get("content")
        if not isinstance(name, str) or not isinstance(content, str):
            return 204, "delivery notice without an artifact"
        kind = artifact_kind(name)
        if kind is None:
            return 204, f"ignored unrecognized artifact {name}"
        try:
            raw = base64.b64decode(content, validate=True)
        except binascii.Error:
            return 400, f"{name} content is not base64"
        with self._lock:
            if kind == "description":
                self._parts[kind] = raw.decode("utf-8", errors="replace").strip()
            elif kind == "pass_report":
                text = raw.decode("utf-8", errors="replace").strip()
                try:
                    self._parts[kind] = json.loads(text)
                except json.JSONDecodeError:
                    self._parts[kind] = text
            else:
                self._parts[kind] = raw
        return 204, f"stored {kind} from {name} ({len(raw)} bytes)"

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            parts = dict(self._parts)
        captured = parts.get("captured")
        segmented = parts.get("segmented")

        def image(content: Any) -> str | None:
            if not isinstance(content, bytes):
                return None
            encoded = base64.b64encode(content).decode("ascii")
            return f"data:{_media_type(content)};base64,{encoded}"

        received = [
            name
            for name, key in (
                ("captured image", "captured"),
                ("segmented image", "segmented"),
                ("description", "description"),
                ("pass report", "pass_report"),
            )
            if key in parts
        ]
        return {
            "captured_image": image(captured),
            "segmented_image": image(segmented),
            "description": parts.get("description"),
            "pass_report": parts.get("pass_report"),
            "received": received,
        }


def make_handler(store: ResultStore) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if path == "/":
                body = _PAGE.encode()
                self._send(200, "text/html; charset=utf-8", body)
                return
            if path == RESULTS_PATH:
                body = json.dumps(store.snapshot()).encode()
                self._send(200, "application/json", body)
                return
            self.send_error(404)

        def do_POST(self) -> None:
            path = urlsplit(self.path).path
            if path != WEBHOOK_PATH:
                self.send_error(404)
                return
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > MAX_WEBHOOK_BYTES:
                print(f"webhook rejected: invalid size {length}", flush=True)
                self.send_error(413 if length > MAX_WEBHOOK_BYTES else 400)
                return
            try:
                payload = json.loads(self.rfile.read(length))
            except json.JSONDecodeError:
                print("webhook rejected: invalid JSON", flush=True)
                self.send_error(400)
                return
            status, reason = store.ingest(payload)
            print(f"webhook {status}: {reason}", flush=True)
            if status == 204:
                self.send_response(204)
                self.end_headers()
                return
            self.send_error(status)

        def _send(self, status: int, content_type: str, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            return

    return Handler


def serve(host: str, port: int, store: ResultStore | None = None) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), make_handler(store or ResultStore()))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Listen for CONOPS imaging results and show them in a browser."
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open the dashboard in a browser.",
    )
    args = parser.parse_args(argv)
    server = serve(args.host, args.port)
    bound_host, bound_port = server.server_address[:2]
    browser_host = "127.0.0.1" if bound_host in ("0.0.0.0", "::") else bound_host
    dashboard_url = f"http://{browser_host}:{bound_port}/"
    webhook_url = f"http://{browser_host}:{bound_port}{WEBHOOK_PATH}"
    print(f"dashboard {dashboard_url}", flush=True)
    print(f"webhook   {webhook_url}", flush=True)
    print(
        "Set DOWNLINK_CALLBACK_URL to a public HTTPS address that forwards to this webhook.",
        flush=True,
    )
    if not args.no_browser:
        webbrowser.open(dashboard_url)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        print("stopping", flush=True)
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
