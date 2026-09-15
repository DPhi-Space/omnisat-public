import base64
import json
import runpy
from pathlib import Path

ROOT = Path(__file__).parents[2]


def load_example(relative_path: str) -> dict:
    return runpy.run_path(ROOT / relative_path)


def test_imaging_example_saves_image_and_redacted_metadata(tmp_path):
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
        "path": "logs",
        "query": '{service="customer-controller"}',
        "token": "test-token",
        "parameters": {"limit": "20"},
    }
