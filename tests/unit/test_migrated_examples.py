from pathlib import Path

import yaml

ROOT = Path(__file__).parents[2]
EXAMPLES = ROOT / "docs/examples"


def test_all_migrated_manifests_are_valid_yaml():
    manifests = [
        *EXAMPLES.glob("ai/*.yaml"),
        *EXAMPLES.glob("gpu/*.yaml"),
        *EXAMPLES.glob("image-builds/**/*.yaml"),
        *EXAMPLES.glob("workloads/**/*.yaml"),
        *EXAMPLES.glob("build-storage/*.yaml"),
    ]

    relative_paths = {path.relative_to(EXAMPLES).as_posix() for path in manifests}
    assert relative_paths == {
        "ai/vllm-burst.yaml",
        "ai/vllm-chat.yaml",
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
        *EXAMPLES.glob("ai/*.yaml"),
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


def test_build_storage_example_preserves_omitted_default_mount():
    manifest = yaml.safe_load((EXAMPLES / "build-storage/workload.yaml").read_text())
    build = yaml.safe_load((EXAMPLES / "build-storage/image-build.yaml").read_text())

    assert build["volume"] == "default"
    for component in manifest["spec"]["components"]:
        assert "mounts" not in component
    assert (
        "/data/results/build-demo.txt"
        in (EXAMPLES / "build-storage/app.py").read_text()
    )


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
        *EXAMPLES.glob("ai/**/*"),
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
