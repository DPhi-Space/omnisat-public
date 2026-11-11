#!/usr/bin/env python3
"""Prepare only public provenance before a container build."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from check_cli_compatibility import POLICY, git, selected, working_inputs

ROOT = Path(__file__).resolve().parents[1]
PIN = "48f45516f34ae1e9e0be175a83ea97fa33b41d63"

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--require-clean", action="store_true")
    args = parser.parse_args()
    revision = git(ROOT, "rev-parse", "HEAD")
    if args.require_clean and git(ROOT, "status", "--porcelain", "--untracked-files=all"):
        raise SystemExit("Publication requires a clean checkout")
    if args.require_clean:
        import os
        expected = os.environ.get("GITHUB_SHA", revision)
        if revision != expected:
            raise SystemExit("CI source revision mismatch")
    assert json.loads((ROOT / "cli-compatibility-policy.json").read_text()) == POLICY
    baseline = {}
    for record in subprocess.check_output(["git", "-C", str(ROOT), "ls-tree", "-rz", PIN]).split(b"\0"):
        if not record:
            continue
        meta, name = record.split(b"\t", 1)
        name = name.decode()
        if selected(name):
            mode, kind, oid = meta.decode().split()
            if kind != "blob" or mode not in ("100644", "100755"):
                raise SystemExit("Invalid baseline mode")
            data = subprocess.check_output(["git", "-C", str(ROOT), "cat-file", "blob", oid])
            baseline[name] = {"sha256": hashlib.sha256(data).hexdigest(), "executable": mode == "100755"}
    if baseline != working_inputs(ROOT):
        raise SystemExit("Supported CLI pin does not match current CLI inputs; review policy and pin deliberately")
    public = ["package.json", "package-lock.json", "docusaurus.config.js", "sidebars.js", "publication-manifest.json", "cli-compatibility-policy.json", "server.mjs", "mcp-worker.mjs", "docs-server-config.mjs"]
    for directory in ("docs", "static", "src/css", "src/pages", "src/components", "tests/docs", "runtime"):
        public.extend(p.relative_to(ROOT).as_posix() for p in (ROOT / directory).rglob("*") if p.is_file())
    public.extend("scripts/" + n for n in ("content.cjs", "publication-plugin.cjs", "publication.cjs", "source-indexer.mjs", "publication-status.cjs", "check_cli_compatibility.py", "current_guidance.py"))
    inputs = {}
    for name in sorted(set(public)):
        path = ROOT / name
        if path.is_symlink():
            raise SystemExit("Symlink build input")
        inputs[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    status = {"schemaVersion": 1, "documentationRevision": revision,
              "supportedCliRevision": PIN,
              "publicationVerification": "unverified" if git(ROOT, "status", "--porcelain", "--untracked-files=all") else "verified",
              "onboardingPath": "/docs/guides/agent-onboarding", "impactNotesPath": "/docs/impact-notes",
              "compatibilityPolicy": POLICY, "cliInputs": baseline}
    output = ROOT / ".publication"
    output.mkdir(exist_ok=True)
    (output / "status.json").write_text(json.dumps(status, indent=2) + "\n")
    (output / "inputs.json").write_text(json.dumps(inputs, indent=2) + "\n")
    print("Publication " + revision + ": " + status["publicationVerification"])

if __name__ == "__main__":
    main()
