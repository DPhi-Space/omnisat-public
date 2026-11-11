#!/usr/bin/env python3
"""Read-only source compatibility check. No CLI imports or network operations."""
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
from urllib.parse import unquote, urlparse

POLICY = {'version': 1, 'pythonRoots': ['src/omnicloud_cli'], 'trees': ['config'], 'files': ['pyproject.toml', 'uv.lock', 'scripts/setup-client.sh', 'scripts/setup_client.py', 'scripts/setup-banner.txt', 'certs/omnicloud-platform-root-ca.crt', 'certs/omnicloud-platform-root-ca.sha256']}

def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], stderr=subprocess.DEVNULL).decode().strip()

def safe_path(root, name):
    if not isinstance(name, str) or not name or "\\" in name or "\x00" in name:
        raise ValueError("invalid input path")
    path = PurePosixPath(name)
    if path.is_absolute() or any(p in ("", ".", "..") for p in name.split("/")):
        raise ValueError("escaping input path")
    target = root
    for part in path.parts:
        target = target / part
        if target.is_symlink():
            raise ValueError("symlink input: " + name)
    if not target.resolve().is_relative_to(root.resolve()):
        raise ValueError("escaping input path")
    return target

def selected(name):
    return (name in POLICY["files"] or
            any(name.startswith(p + "/") for p in POLICY["trees"]) or
            any(name.startswith(p + "/") and name.endswith(".py") and "__pycache__" not in name.split("/") for p in POLICY["pythonRoots"]))

def fingerprint(path):
    info = path.stat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("non-file input")
    return {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "executable": bool(info.st_mode & 0o111)}

def working_inputs(root):
    names = set(POLICY["files"])
    for tree in POLICY["trees"] + POLICY["pythonRoots"]:
        directory = safe_path(root, tree)
        if not directory.exists():
            continue
        for base, dirs, files in os.walk(directory, followlinks=False):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for name in dirs + files:
                relative = (Path(base) / name).relative_to(root).as_posix()
                safe_path(root, relative)  # Reject symlink directories as well.
                if selected(relative) and not (Path(base) / name).is_dir():
                    names.add(relative)
    return {name: fingerprint(safe_path(root, name)) for name in sorted(names) if safe_path(root, name).exists()}

def index_inputs(root):
    result = {}
    raw = subprocess.check_output(["git", "-C", str(root), "ls-files", "--stage", "-z"])
    for record in raw.split(b"\0"):
        if not record:
            continue
        metadata, name = record.split(b"\t", 1)
        name = name.decode()
        if selected(name):
            safe_path(root, name)
            mode, oid, stage = metadata.decode().split()
            if stage != "0" or mode not in ("100644", "100755"):
                raise ValueError("uncertain staged input: " + name)
            data = subprocess.check_output(["git", "-C", str(root), "cat-file", "blob", oid], stderr=subprocess.DEVNULL)
            result[name] = {"sha256": hashlib.sha256(data).hexdigest(), "executable": mode == "100755"}
    return result

def installed_here(root):
    # Inspect metadata only: do not import customer code or execute the CLI.
    dist = importlib.metadata.distribution("omnicloud-cli")
    direct = json.loads(dist.read_text("direct_url.json") or "null")
    if not direct or direct.get("dir_info", {}).get("editable") is not True:
        return False
    url = urlparse(direct.get("url", ""))
    if url.scheme != "file" or url.netloc not in ("", "localhost"):
        return False
    if Path(unquote(url.path)).resolve() != root:
        return False
    spec = __import__("importlib.machinery", fromlist=["PathFinder"]).PathFinder.find_spec("omnicloud_cli")
    return bool(spec and spec.origin and Path(spec.origin).resolve() == root / "src/omnicloud_cli/__init__.py")

def check(root, status, source_only=False):
    root = Path(root).resolve()
    try:
        if not isinstance(status, dict):
            raise ValueError("status must be an object")
        if status.get("schemaVersion") != 1 or status.get("compatibilityPolicy") != POLICY:
            raise ValueError("missing or unsupported compatibility schema/policy")
        for key in ("documentationRevision", "supportedCliRevision"):
            if not re.fullmatch(r"[0-9a-f]{40}", status.get(key, "")):
                raise ValueError("missing revision evidence")
        baseline = status.get("cliInputs")
        if not isinstance(baseline, dict) or not baseline or not set(POLICY["files"]).issubset(baseline):
            raise ValueError("missing baseline data")
        for name, value in baseline.items():
            safe_path(root, name)
            if not selected(name) or not isinstance(value, dict) or not re.fullmatch(r"[0-9a-f]{64}", value.get("sha256", "")) or type(value.get("executable")) is not bool:
                raise ValueError("invalid baseline input")
        if Path(git(root, "rev-parse", "--show-toplevel")).resolve() != root:
            raise ValueError("checkout Git evidence missing")
        git(root, "rev-parse", "--verify", "HEAD")
        actual = working_inputs(root)
        missing = sorted(baseline.keys() - actual.keys())
        additional = sorted(actual.keys() - baseline.keys())
        changed = sorted(n for n in baseline.keys() & actual.keys() if baseline[n] != actual[n])
        staged = index_inputs(root)
        staged_differences = sorted(n for n in baseline.keys() | staged.keys() if baseline.get(n) != staged.get(n))
        differences = {"missing": missing, "additional": additional, "changed": changed, "staged": staged_differences}
        if any(differences.values()):
            return {"result": "incompatible", **differences}
        if status.get("publicationVerification") != "verified":
            raise ValueError("publication is unverified")
        if not source_only and not installed_here(root):
            raise ValueError("editable-install provenance uncertain; run with the CLI environment's Python or use --source-only")
        return {"result": "compatible", "scope": "source-only" if source_only else "source-and-editable-install-location", **differences}
    except (ValueError, OSError, subprocess.SubprocessError, importlib.metadata.PackageNotFoundError, TypeError, KeyError) as error:
        return {"result": "unverified", "reason": str(error)}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("status", type=Path, help="downloaded /agent-content/status.json")
    parser.add_argument("--source-only", action="store_true", help="verify source only; does not establish the installed CLI location")
    args = parser.parse_args()
    try:
        result = check(args.checkout, json.loads(args.status.read_text()), args.source_only)
    except (ValueError, OSError) as error:
        result = {"result": "unverified", "reason": str(error)}
    print(json.dumps(result, sort_keys=True))
    return {"compatible": 0, "incompatible": 1, "unverified": 2}[result["result"]]

if __name__ == "__main__":
    sys.exit(main())
