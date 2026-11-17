"""Per-user Windows URL handoff for an active WSL setup attempt.

The Windows launcher delivers the callback over stdin to this file's receiver.
Only fixed routing metadata crosses the WSL command line; callbacks use stdin.
"""

import base64
import json
import os
import platform
import pwd
import queue
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

TEAM = "dphispace"
SCRIPT = Path(__file__).with_name("wsl_bridge.ps1")


class BridgeError(Exception):
    pass


def is_wsl():
    return sys.platform == "linux" and (
        bool(os.environ.get("WSL_INTEROP")) or "microsoft" in platform.release().lower()
    )


def valid_callback(value):
    try:
        parsed = urlsplit(value)
        return (
            len(value) <= 32768
            and parsed.scheme == "com.cloudflare.warp"
            and parsed.netloc == f"{TEAM}.cloudflareaccess.com"
            and parsed.path == "/auth"
            and bool(parse_qs(parsed.query).get("token", [""])[0])
            and not parsed.fragment
            and not re.search(r'[\s\x00-\x1f"<>]', value)
        )
    except ValueError:
        return False


def enrollment_urls(output):
    """Only disclose HTTPS URLs for the expected enrollment host."""
    if not isinstance(output, str):
        return []
    urls = []
    for candidate in re.findall(r'https://[^\s<>"\x1b]+', output):
        candidate = candidate.rstrip("'.,)")
        try:
            parsed = urlsplit(candidate)
            if (
                parsed.netloc == f"{TEAM}.cloudflareaccess.com"
                and candidate not in urls
            ):
                urls.append(candidate)
        except ValueError:
            pass
    return urls


def powershell(mode, config=None):
    executable = shutil.which("powershell.exe")
    if not executable:
        raise BridgeError(
            "Windows PowerShell is unavailable. Enable Windows interop in WSL and rerun setup."
        )
    encoded_config = base64.b64encode(json.dumps(config or {}).encode()).decode()
    # The script is installer-owned code; configuration is data encoded separately.
    command = (
        "& {\n"
        + SCRIPT.read_text()
        + "\n} -Mode '"
        + mode
        + "' -ConfigBase64 '"
        + encoded_config
        + "'"
    )
    try:
        result = subprocess.run(
            [executable, "-NoProfile", "-NonInteractive", "-Command", "-"],
            input=command + "\n\n",
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise BridgeError(
            "Windows enrollment bridge could not run. Check Windows interop and PowerShell policy."
        ) from None
    if result.returncode or "OMNICLOUD_BRIDGE_OK" not in result.stdout:
        # No callbacks are ever sent through this administrative path.
        message = result.stderr.strip()
        raise BridgeError(
            message
            or "Windows blocked the enrollment bridge. Check PowerShell policy and protocol associations."
        )


def remove():
    if is_wsl():
        powershell("Remove")


def receive(directory):
    """Validate a private, live session before delivering stdin to warp-cli."""
    directory = Path(directory)
    try:
        info = directory.lstat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
        ):
            return 1
        session = json.loads((directory / "session.json").read_text())
        if session["deadline"] <= time.time():
            return 1
        # O_EXCL prevents multiple processes from submitting the same attempt.
        fd = os.open(
            directory / "submitted", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600
        )
        os.close(fd)
        callback = sys.stdin.readline(32770).rstrip("\r\n")
        if not valid_callback(callback):
            (directory / "result").write_text("invalid")
            return 1
        try:
            result = subprocess.run(
                ["warp-cli", "--accept-tos", "registration", "token", callback],
                capture_output=True,
                timeout=30,
            )
            success = result.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            success = False
        (directory / "result").write_text("accepted" if success else "failed")
        return 0 if success else 1
    except (OSError, ValueError, KeyError, TypeError):
        return 1


def start_registration(directory, emit):
    """Capture URLs requested by WARP rather than inventing a login URL."""
    opener = directory / "xdg-open"
    opener.write_text(
        "#!/bin/sh\nexec "
        + shlex.quote(sys.executable)
        + " -c 'import sys; print(sys.argv[1], flush=True)' \"$1\"\n"
    )
    opener.chmod(0o700)
    env = dict(
        os.environ,
        BROWSER=str(opener),
        PATH=str(directory) + os.pathsep + os.environ.get("PATH", ""),
    )
    try:
        process = subprocess.Popen(
            ["warp-cli", "--accept-tos", "registration", "new", TEAM],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=env,
        )
    except OSError:
        raise BridgeError("Could not start WARP enrollment.") from None
    lines = queue.Queue()

    def read_output():
        for line in process.stdout:
            lines.put(line)
        lines.put(None)

    reader = threading.Thread(target=read_output, daemon=True)
    reader.start()
    seen = set()
    deadline = time.monotonic() + 120
    try:
        while time.monotonic() < deadline:
            try:
                line = lines.get(timeout=0.2)
            except queue.Empty:
                continue
            if line is None:
                break
            for url in enrollment_urls(line):
                if url not in seen:
                    seen.add(url)
                    emit(url)
        else:
            raise BridgeError(
                "WARP enrollment command timed out. Rerun setup to start fresh."
            )
        if process.wait(timeout=5):
            raise BridgeError(
                "WARP could not start enrollment. Check its background service and rerun setup."
            )
        if not seen:
            raise BridgeError(
                "WARP did not expose an enrollment URL. No URL was fabricated; check the client version and browser integration."
            )
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        process.stdout.close()
        reader.join(timeout=1)


def enroll(registration_show, show, *, clock=time.monotonic, sleep=time.sleep):
    distro = os.environ.get("WSL_DISTRO_NAME")
    if not distro or not shutil.which("wsl.exe"):
        raise BridgeError(
            "Cannot identify this WSL distribution or find wsl.exe. Enable Windows interop and rerun setup."
        )
    show(
        "ACTION REQUIRED",
        "Setup installs a per-user Windows callback handler for Cloudflare enrollment into this WSL distribution. Sign in at the URL below, then allow Edge to open Cloudflare One Client.",
    )
    powershell(
        "Install",
        {
            "script": base64.b64encode(SCRIPT.read_bytes()).decode(),
            "launcher": base64.b64encode(
                SCRIPT.with_name("wsl_bridge_launcher.cs").read_bytes()
            ).decode(),
        },
    )
    with tempfile.TemporaryDirectory(prefix="omnicloud-enrollment-") as temporary:
        directory = Path(temporary)
        (directory / "session.json").write_text(
            json.dumps({"deadline": time.time() + 300})
        )
        attempt = uuid.uuid4().hex
        arguments = subprocess.list2cmdline(
            [
                "--distribution",
                distro,
                "--user",
                pwd.getpwuid(os.getuid()).pw_name,
                "--exec",
                sys.executable,
                str(Path(__file__).resolve()),
                "--receive",
                str(directory),
            ]
        )
        powershell("Start", {"id": attempt, "arguments": arguments})
        try:
            start_registration(directory, lambda url: print(url, flush=True))
            deadline = clock() + 180
            while clock() < deadline:
                registration = registration_show()
                if registration is not None:
                    return registration
                result = directory / "result"
                if result.exists() and result.read_text() in {"failed", "invalid"}:
                    raise BridgeError(
                        "Cloudflare rejected the callback. Rerun setup and complete a fresh browser sign-in promptly."
                    )
                sleep(2)
            raise BridgeError(
                "Browser enrollment did not reach WSL. Check Edge's external-app prompt and Windows protocol association, then rerun setup. No callback needs to be copied."
            )
        finally:
            try:
                powershell("Finish", {"id": attempt})
            except BridgeError:
                show(
                    "ACTION REQUIRED",
                    "Windows enrollment bridge cleanup could not finish. "
                    "The enrollment result is unchanged; any remaining attempt "
                    "expires within five minutes.",
                )


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--receive":
        raise SystemExit(receive(sys.argv[2]))
    raise SystemExit(2)
