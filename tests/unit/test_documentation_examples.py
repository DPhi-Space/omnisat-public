import base64
import io
import json
import runpy
import urllib.error
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parents[2]


def load_example(relative_path: str) -> dict:
    return runpy.run_path(ROOT / relative_path)


def test_imaging_example_saves_image_and_redacted_metadata(tmp_path, capsys):
    example = load_example("docs/examples/imaging/capture.py")
    example["save_capture"].__globals__["OUTPUT_DIRECTORY"] = tmp_path

    example["save_capture"](
        {
            "provider": "offline-stub",
            "image_content_base64": base64.b64encode(b"jpeg-data").decode(),
            "image_size_bytes": 9,
        }
    )

    assert (tmp_path / "capture.jpg").read_bytes() == b"jpeg-data"
    assert json.loads((tmp_path / "capture.json").read_text()) == {
        "provider": "offline-stub",
        "image_size_bytes": 9,
    }
    output = capsys.readouterr().out
    assert "phase=capture-saved" in output
    assert base64.b64encode(b"jpeg-data").decode() not in output


def test_imaging_example_logs_bounded_http_error(monkeypatch):
    example = load_example("docs/examples/imaging/capture.py")
    response_body = b'{"detail":"source_clock_stalled"}' + b"x" * 3000
    http_error = urllib.error.HTTPError(
        "https://api.dphi.space/camera/api/v1/access",
        503,
        "Service Unavailable",
        {},
        io.BytesIO(response_body),
    )

    def raise_http_error(*args, **kwargs):
        raise http_error

    monkeypatch.setattr(urllib.request, "urlopen", raise_http_error)

    try:
        example["request_json"]("https://api.dphi.space/camera/api/v1/access")
    except RuntimeError as exc:
        message = str(exc)
    else:
        raise AssertionError("request_json did not report the HTTP error")

    assert message.startswith("GET request returned HTTP 503:")
    assert "source_clock_stalled" in message
    assert len(message) < 2200


def test_telemetry_example_writes_both_query_results(tmp_path):
    example = load_example("docs/examples/telemetry/query.py")
    main_globals = example["main"].__globals__
    main_globals["OUTPUT"] = tmp_path / "telemetry-query.json"
    main_globals["workload_token"] = lambda: "test-token"
    main_globals["telemetry_query"] = lambda path, query, token, **parameters: {
        "path": path,
        "query": query,
        "token": token,
        "parameters": parameters,
    }

    example["main"]()

    result = json.loads((tmp_path / "telemetry-query.json").read_text())
    assert result["metrics"]["path"] == "metrics"
    assert result["logs"] == {
        "path": "logs/range",
        "query": '{service="customer-controller"}',
        "token": "test-token",
        "parameters": {
            "start": str(int(datetime.fromisoformat(result["logStart"]).timestamp())),
            "end": str(int(datetime.fromisoformat(result["logEnd"]).timestamp())),
            "limit": "20",
        },
    }
