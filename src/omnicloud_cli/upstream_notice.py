"""Read-only upstream comparison for interactive CLI startup."""

import os
import re
import subprocess
from pathlib import Path

from rich.console import Console
from rich.text import Text

_OFFICIAL_REPO = "https://github.com/DPhi-Space/omnisat-public.git"
_MAIN = "refs/heads/main"
_SHA = re.compile(r"[0-9a-f]{40}")


def show_upstream_notice() -> None:
    root = Path(__file__).resolve().parents[2]
    # A worktree has a .git file while an ordinary clone has a .git directory.
    if not (root / ".git").exists() or not (root / "pyproject.toml").is_file():
        return
    env = {
        key: value for key, value in os.environ.items() if not key.startswith("GIT_")
    }
    env["GIT_TERMINAL_PROMPT"] = "0"

    def git(*args: str, timeout: int) -> str:
        return subprocess.run(
            ["git", "-c", "credential.helper=", "-C", str(root), *args],
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=True,
            timeout=timeout,
        ).stdout.strip()

    try:
        local = git("rev-parse", "--verify", "HEAD", timeout=1)
        if not _SHA.fullmatch(local):
            return
        remote = git("ls-remote", "--exit-code", _OFFICIAL_REPO, _MAIN, timeout=3)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return
    upstream, _, ref = remote.partition("\t")
    if ref == _MAIN and _SHA.fullmatch(upstream) and upstream != local:
        console = Console(stderr=True)
        warning = Text("[WARNING] Official OmniCloud main is at ", style="bold yellow")
        warning.append(upstream[:7], style="green")
        warning.append(". This checkout is at ")
        warning.append(local[:7], style="red")
        warning.append(".")
        console.print()
        console.print(warning, soft_wrap=True)
        console.print()
        console.print("Press Enter to continue.", style="bold")
        try:
            input()
        except EOFError:
            return
