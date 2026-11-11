#!/usr/bin/env python3
"""Require an impact note or a base-specific, path-specific review rationale."""
import argparse
import json
from pathlib import Path
import re
import subprocess
from check_cli_compatibility import selected

FIELDS = ("### Affected behavior", "### Supported CLI revision", "### Migration and replacement guidance", "### Documentation links")

def validate(changed, note, note_changed, rationale=None, base=None):
    relevant = sorted(p for p in changed if selected(p) or p == "docs/getting-started.md" or p.startswith(("docs/guides/", "docs/reference/", "docs/examples/")))
    if not relevant:
        return
    if note_changed:
        if not all(field in note for field in FIELDS) or not re.search(r"`[0-9a-f]{40}`", note) or not re.search(r"\]\([^)]+\.md", note):
            raise ValueError("impact note needs affected behavior, supported revision, migration guidance and documentation links")
        return
    if rationale and rationale.get("baseRevision") == base and rationale.get("paths") == relevant and rationale.get("reason", "").strip():
        return
    raise ValueError("relevant changes require an impact note or explicit base/path-specific no-impact rationale")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    def git(*args):
        return subprocess.check_output(["git", "-C", str(root), *args]).decode().strip()
    base = git("rev-parse", args.base)
    changed = git("diff", "--name-only", base, "HEAD").splitlines()
    rationale_path = root / "impact-review.json"
    rationale = json.loads(rationale_path.read_text()) if rationale_path.exists() else None
    validate(changed, (root / "docs/impact-notes.md").read_text(), "docs/impact-notes.md" in changed, rationale, base)
    print("Impact review passed")

if __name__ == "__main__":
    main()
