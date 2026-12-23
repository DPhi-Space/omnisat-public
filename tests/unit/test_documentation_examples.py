import json
import runpy
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parents[2]


def load_example(relative_path: str) -> dict:
    return runpy.run_path(ROOT / relative_path)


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
    assert result["metricQuery"] == 'telemetry_value{name="obc.satellite.orientation.roll"}'
    start = int(datetime.fromisoformat(result["metricStart"]).timestamp())
    end = int(datetime.fromisoformat(result["metricEnd"]).timestamp())
    assert end - start == 120
    assert result["metricEnd"] == result["logEnd"]
    assert result["metrics"] == {
        "path": "metrics/range",
        "query": result["metricQuery"],
        "token": "test-token",
        "parameters": {"start": str(start), "end": str(end), "step": "5s"},
    }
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


def test_telemetry_example_preserves_empty_and_populated_responses(tmp_path):
    example = load_example("docs/examples/telemetry/query.py")
    env = example["main"].__globals__
    env["OUTPUT"] = tmp_path / "query.json"
    env["workload_token"] = lambda: "tenant-fixture"
    for samples in ([], [{"values": [[123, "1.25"], [128, "1.35"]]}]):
        def request(url, headers):
            assert headers == {"Authorization": "Bearer tenant-fixture"}
            if "/metrics/range?" in url:
                assert "obc.satellite.orientation.roll" in url
                return {"data": {"result": samples}}
            assert "/logs/range?" in url and "customer-controller" in url
            return {"data": {"result": []}}

        env["request_json"] = request
        example["main"]()
        output = json.loads(env["OUTPUT"].read_text())
        assert output["metrics"]["data"]["result"] == samples
        assert output["logs"]["data"]["result"] == []
        assert "tenant-fixture" not in env["OUTPUT"].read_text()
