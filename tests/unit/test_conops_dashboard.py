"""The local CONOPS results dashboard stores each relay delivery and shows it."""

import base64
import importlib.util
import json
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).parents[2]
DASHBOARD = ROOT / "docs/examples/conops-imaging/dashboard.py"


def _load_dashboard():
    specification = importlib.util.spec_from_file_location("conops_dashboard", DASHBOARD)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


dashboard = _load_dashboard()


def _post(port: int, payload: dict) -> int:
    body = json.dumps(payload).encode()
    request = Request(
        f"http://127.0.0.1:{port}/webhook",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request) as response:
        return response.status


def test_artifact_names_map_onto_the_four_panels():
    assert dashboard.artifact_kind("conops_capture-pod-capture") == "captured"
    assert dashboard.artifact_kind("conops_capture-pod-segmented") == "segmented"
    assert dashboard.artifact_kind("conops_capture-pod-report") == "description"
    assert dashboard.artifact_kind("conops_capture-pod-pass") == "pass_report"
    assert dashboard.artifact_kind("conops_capture-pod") is None


def test_a_delivery_notice_without_a_file_is_ignored():
    store = dashboard.ResultStore()

    status, reason = store.ingest({"downlink_id": "d1", "status": "completed"})

    assert status == 204
    assert store.snapshot()["received"] == []
    assert "without an artifact" in reason


def test_the_page_shows_each_result_as_the_webhook_receives_it():
    store = dashboard.ResultStore()
    server = dashboard.serve("127.0.0.1", 0, store)
    port = server.server_address[1]
    capture = b"\x89PNG\r\n\x1a\ncapture"
    segmented = b"\x89PNG\r\n\x1a\nsegmented"
    try:
        assert _post(
            port,
            {
                "name": "conops_capture-pod-capture",
                "content": base64.b64encode(capture).decode(),
            },
        ) == 204
        assert _post(
            port,
            {
                "name": "conops_capture-pod-report",
                "content": base64.b64encode(b"a river delta\n").decode(),
            },
        ) == 204
        assert _post(
            port,
            {
                "name": "conops_capture-pod-pass",
                "content": base64.b64encode(
                    b'{"target": "Rome", "duration_s": 2}\n'
                ).decode(),
            },
        ) == 204
        assert _post(
            port,
            {
                "name": "conops_capture-pod-segmented",
                "content": base64.b64encode(segmented).decode(),
            },
        ) == 204

        with urlopen(f"http://127.0.0.1:{port}/api/results") as response:
            body = json.load(response)
        with urlopen(f"http://127.0.0.1:{port}/") as response:
            page = response.read().decode()
    finally:
        server.shutdown()
        server.server_close()

    assert body["description"] == "a river delta"
    assert body["pass_report"] == {"target": "Rome", "duration_s": 2}
    assert body["captured_image"].startswith("data:image/png;base64,")
    assert base64.b64decode(body["captured_image"].split(",", 1)[1]) == capture
    assert base64.b64decode(body["segmented_image"].split(",", 1)[1]) == segmented
    assert body["received"] == [
        "captured image",
        "segmented image",
        "description",
        "pass report",
    ]
    assert "Captured image" in page
    assert "Segmented image" in page
    assert "Description" in page
    assert "Pass report" in page
