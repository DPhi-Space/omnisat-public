import os
import runpy
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[2]
EXAMPLES = ROOT / "docs/examples"


def test_all_migrated_manifests_are_valid_yaml():
    manifests = [
        *EXAMPLES.glob("llm/*.yaml"),
        *EXAMPLES.glob("gpu/*.yaml"),
        *EXAMPLES.glob("image-builds/**/*.yaml"),
        *EXAMPLES.glob("workloads/**/*.yaml"),
        *EXAMPLES.glob("build-storage/*.yaml"),
    ]

    relative_paths = {path.relative_to(EXAMPLES).as_posix() for path in manifests}
    assert relative_paths == {
        "llm/vllm-burst.yaml",
        "llm/vllm-chat.yaml",
        "build-storage/image-build.yaml",
        "build-storage/workload.yaml",
        "gpu/cuda-burst.yaml",
        "gpu/cuda-multi.yaml",
        "gpu/cuda-service.yaml",
        "gpu/vllm-camera.yaml",
        "image-builds/long-running/build.yaml",
        "image-builds/offline-cache/build.yaml",
        "image-builds/private-parent/build.yaml",
        "image-builds/smoke/build.yaml",
        "image-builds/smoke/run.yaml",
        "workloads/basic/jobs.yaml",
        "workloads/basic/multi-service.yaml",
        "workloads/basic/service-client.yaml",
        "workloads/basic/service-server.yaml",
        "workloads/diagnostics/egress-policy.yaml",
        "workloads/diagnostics/fails.yaml",
        "workloads/diagnostics/unauthorized-image-pull.yaml",
        "workloads/integrations/services-tester.yaml",
        "workloads/integrations/telemetry.yaml",
        "workloads/lifecycle/job-endpoint-reuse.yaml",
        "workloads/lifecycle/job-endpoint.yaml",
        "workloads/lifecycle/log-pagination.yaml",
        "workloads/storage/named-mounts.yaml",
    }
    for manifest in manifests:
        assert isinstance(yaml.safe_load(manifest.read_text()), dict), manifest


def test_workload_manifests_have_current_component_shape():
    manifests = [
        *EXAMPLES.glob("llm/*.yaml"),
        *EXAMPLES.glob("gpu/*.yaml"),
        *EXAMPLES.glob("workloads/**/*.yaml"),
        EXAMPLES / "image-builds/smoke/run.yaml",
        EXAMPLES / "build-storage/workload.yaml",
    ]

    for manifest_path in manifests:
        manifest = yaml.safe_load(manifest_path.read_text())
        components = manifest["spec"]["components"]
        assert components, manifest_path
        assert len({component["name"] for component in components}) == len(components)
        for component in components:
            assert component["mode"] in {"job", "service"}, manifest_path
            assert component["image"], manifest_path
            for mount in component.get("mounts") or []:
                assert set(mount) == {"volume", "path"}, manifest_path
                assert mount["path"].startswith("/"), manifest_path


def test_named_mount_example_shares_volume_at_configured_path():
    manifest = yaml.safe_load(
        (EXAMPLES / "workloads/storage/named-mounts.yaml").read_text()
    )
    writer, reader = manifest["spec"]["components"]

    assert writer["mounts"] == [{"volume": "results", "path": "/output"}]
    assert reader["mounts"] == [{"volume": "results", "path": "/output"}]
    assert "/output/artifact.txt" in writer["command"][-1]
    assert "/output/artifact.txt" in reader["command"][-1]


def test_build_storage_walkthrough_uses_one_default_volume_directory():
    demo = EXAMPLES / "build-storage"
    guide = (ROOT / "docs/guides/image-builds-storage.md").read_text()
    build = yaml.safe_load((demo / "image-build.yaml").read_text())
    manifest = yaml.safe_load((demo / "workload.yaml").read_text())
    (component,) = manifest["spec"]["components"]
    directory = next(e["value"] for e in component["env"] if e["name"] == "DEMO_DIR")

    assert build["volume"] == "default"
    assert "mounts" not in component
    assert build["contextPath"] == f"{directory}/source"
    assert build["dockerfilePath"] == f"{directory}/source/Dockerfile"
    for filename in ["Dockerfile", "app.py"]:
        local = (demo / filename).relative_to(ROOT)
        assert f"storage uplink default {local} {directory}/source/{filename}" in guide
    assert f"message.txt {directory}/inputs/message.txt" in guide
    assert f"storage downlink default {directory}/results/build-demo.txt " in guide
    assert f"/data/{directory}/inputs/message.txt" in guide
    assert f"/data/{directory}/results/build-demo.txt" in guide


@pytest.mark.parametrize("directory", ["", ".", "..", "/data", "demo/../other"])
def test_build_storage_job_rejects_unscoped_paths(tmp_path, monkeypatch, directory):
    copy_message = runpy.run_path(str(EXAMPLES / "build-storage/app.py"))["copy_message"]
    monkeypatch.setenv("DEMO_DIR", directory)
    with pytest.raises(ValueError, match="DEMO_DIR"):
        copy_message(tmp_path)


def test_build_storage_job_keeps_two_runs_separate(tmp_path, monkeypatch):
    copy_message = runpy.run_path(str(EXAMPLES / "build-storage/app.py"))["copy_message"]
    messages = {"build-demo/first": b"first\r\n", "build-demo/second": b"second\n"}
    for directory, content in messages.items():
        source = tmp_path / directory / "inputs/message.txt"
        source.parent.mkdir(parents=True)
        source.write_bytes(content)
        monkeypatch.setenv("DEMO_DIR", directory)
        copy_message(tmp_path)

    for directory, content in messages.items():
        assert (tmp_path / directory / "results/build-demo.txt").read_bytes() == content


def test_migrated_examples_do_not_publish_retired_connection_patterns():
    forbidden = {
        "vllm.dphi.space": "private AI hostname",
        "OMNISAT_GATEWAY_CLUSTER_IP": "gateway ClusterIP override",
        "curl -k": "disabled TLS verification",
        "--resolve": "manual DNS override",
        "--trusted-host": "disabled package-index TLS verification",
        "tenant-b": "real or cross-tenant example identifier",
        "token-not-required": "embedded API-key placeholder",
        "NYPD": "personal-data example",
    }
    files = [
        *EXAMPLES.glob("llm/**/*"),
        *EXAMPLES.glob("gpu/**/*"),
        *EXAMPLES.glob("image-builds/**/*"),
        *EXAMPLES.glob("workloads/**/*"),
    ]

    for path in files:
        if not path.is_file() or path.name == "uv.lock":
            continue
        contents = path.read_text()
        for pattern, description in forbidden.items():
            assert pattern not in contents, f"{path}: {description}"


def test_image_build_examples_use_complete_matching_paths():
    for manifest_path in EXAMPLES.glob("image-builds/**/build.yaml"):
        manifest = yaml.safe_load(manifest_path.read_text())
        dockerfile = ROOT / "docs" / manifest["dockerfilePath"]
        context = ROOT / "docs" / manifest["contextPath"]

        assert dockerfile.is_file(), manifest_path
        assert context.is_dir(), manifest_path


@pytest.mark.parametrize(
    "gateway_http, external_http, expected_exit",
    [("401", "000", 0), ("000", "000", 1), ("401", "403", 1), ("000", "200", 1)],
)
def test_egress_example_reports_both_probes(
    tmp_path, gateway_http, external_http, expected_exit
):
    curl = tmp_path / "curl"
    curl.write_text(
        """#!/bin/sh
for url do :; done
case "$url" in
  https://api.dphi.space/*) status="$GATEWAY_HTTP" ;;
  https://example.com/) status="$EXTERNAL_HTTP" ;;
  *) exit 2 ;;
esac
printf '%s' "$status"
if [ "$status" = 000 ]; then exit 7; fi
"""
    )
    curl.chmod(0o755)
    env = dict(
        os.environ,
        PATH=f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        GATEWAY_HTTP=gateway_http,
        EXTERNAL_HTTP=external_http,
    )
    manifest = yaml.safe_load((EXAMPLES / "workloads/diagnostics/egress-policy.yaml").read_text())
    component = manifest["spec"]["components"][0]
    result = subprocess.run(
        [*component["command"], *component["args"]],
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert result.returncode == expected_exit
    lines = result.stdout.splitlines()
    assert len(lines) == 2
    for line, name, code in zip(
        lines, ("OmniCloud gateway", "External destination"), (gateway_http, external_http)
    ):
        outcome = "no HTTP response (curl exit 7)" if code == "000" else f"reachable (HTTP {code})"
        assert line == f"{name}: {outcome}"


def test_llm_workload_discovers_model_before_sending_one_completion(monkeypatch):
    import io
    import json
    from urllib.parse import parse_qs
    from urllib.request import Request

    manifest = yaml.safe_load((EXAMPLES / "llm/vllm-chat.yaml").read_text())
    script = manifest["spec"]["components"][0]["args"][0]
    token_url = "https://identity.example/token"
    monkeypatch.setenv("OMNISAT_CLIENT_ID", "workload")
    monkeypatch.setenv("OMNISAT_CLIENT_SECRET", "fixture-secret")
    monkeypatch.setenv("OMNISAT_TOKEN_URL", token_url)
    monkeypatch.delenv("VLLM_MODEL", raising=False)
    calls = []

    def request(request: Request, *, timeout: int):
        calls.append((request.get_method(), request.full_url))
        if request.full_url == token_url:
            assert parse_qs(request.data.decode()) == {
                "grant_type": ["client_credentials"],
                "client_id": ["workload"],
                "client_secret": ["fixture-secret"],
            }
            payload = {"access_token": "fixture-token"}
        else:
            assert request.get_header("Authorization") == "Bearer fixture-token"
            if request.get_method() == "GET":
                payload = {"data": [{"id": "fixture-model"}]}
            else:
                assert json.loads(request.data)["model"] == "fixture-model"
                payload = {"choices": []}
        return io.BytesIO(json.dumps(payload).encode())

    monkeypatch.setattr("urllib.request.urlopen", request)
    exec(compile(script, str(EXAMPLES / "llm/vllm-chat.yaml"), "exec"), {})
    assert calls == [
        ("POST", token_url),
        ("GET", "https://api.dphi.space/vllm/v1/models"),
        ("POST", "https://api.dphi.space/vllm/v1/chat/completions"),
    ]
