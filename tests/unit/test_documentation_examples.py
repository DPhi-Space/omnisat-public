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
