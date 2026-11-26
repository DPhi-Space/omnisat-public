"""Interactive client onboarding. Imported by fixture tests without side effects."""

import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENDPOINT = "https://ground.public.dphispace.com"


class SetupError(Exception):
    pass


def show(label, message, *, error=False):
    stream = sys.stderr if error else sys.stdout
    colors = {"OK": "32", "ACTION REQUIRED": "33", "ERROR": "31", "STEP": "36"}
    prefix = label
    if stream.isatty() and "NO_COLOR" not in os.environ:
        prefix = f"\033[{colors.get(label, '36')}m{label}\033[0m"
    print(f"{prefix}: {message}", file=stream, flush=True)


def banner(*, uninstall=False):
    artwork = (ROOT / "scripts/setup-banner.txt").read_text()
    width = shutil.get_terminal_size(fallback=(80, 24)).columns
    if sys.stdout.isatty() and width >= max(map(len, artwork.splitlines())):
        print(artwork, end="", flush=True)
    else:
        print("DPHI SPACE", flush=True)
    print("OmniCloud uninstall" if uninstall else "OmniCloud setup", flush=True)


def step(number, message):
    print(flush=True)
    show("STEP", f"{number}/2 — {message}")


def ask(message):
    return input("ACTION REQUIRED: " + message + " [y/N] ").strip().lower() == "y"


def run(argv, *, capture=False, check=True, timeout=60, input_text=None):
    try:
        result = subprocess.run(
            argv, capture_output=capture, text=True, timeout=timeout, input=input_text
        )
    except subprocess.TimeoutExpired as error:
        raise SetupError(
            f"{Path(argv[0]).name} timed out; rerun setup to retry."
        ) from error
    if check and result.returncode:
        # Command output may contain credential details.
        raise SetupError(f"{Path(argv[0]).name} failed (exit {result.returncode}).")
    return result


def is_arch(release):
    return release.get("ID") == "arch" or "arch" in release.get("ID_LIKE", "").split()


def system():
    name, arch = platform.system(), platform.machine()
    if arch not in ("x86_64", "aarch64", "arm64"):
        raise SetupError(
            "Unsupported architecture. Follow the manual installation guide."
        )
    if name == "Darwin":
        return name, {}
    if name == "Linux":
        release = platform.freedesktop_os_release()
        if release.get("ID") in ("ubuntu", "debian") or is_arch(release):
            return name, release
    raise SetupError(
        "Automatic setup supports macOS, Ubuntu, Debian and Arch Linux (including Omarchy)."
    )


def install_cli(root):
    python = root / ".venv/bin/python"
    if not python.exists():
        if (root / ".venv").exists():
            raise SetupError(
                "Existing .venv is incomplete. Repair it or move it aside before rerunning."
            )
        probe = run(
            [sys.executable, "-c", "import venv, ensurepip"], capture=True, check=False
        )
        if probe.returncode:
            if system()[1].get("ID") in ("ubuntu", "debian") and ask(
                "Install Python venv support using sudo apt-get install python3-venv?"
            ):
                run(["sudo", "apt-get", "install", "python3-venv"], timeout=None)
            else:
                raise SetupError(
                    "Python venv/ensurepip support is required. Repair your Python installation and rerun setup."
                )
        run([sys.executable, "-m", "venv", str(root / ".venv")])
    run([str(python), "-c", "import sys; raise SystemExit(sys.version_info < (3,12))"])
    run([str(python), "-m", "pip", "install", "-e", str(root)], timeout=None)
    return root / ".venv/bin/omnicloud-cli"


def install_clipboard(name, release):
    if name != "Linux":
        return
    if os.environ.get("WAYLAND_DISPLAY"):
        utility, package = "wl-copy", "wl-clipboard"
    elif os.environ.get("DISPLAY"):
        utility = package = "xclip"
    else:
        show(
            "ACTION REQUIRED",
            "Clipboard needs a desktop session; text selection remains available.",
        )
        return
    if shutil.which(utility):
        return
    if is_arch(release):
        show("ACTION REQUIRED", f"Install {package} to enable clipboard copying.")
        return
    if not ask(f"Install {package} for copy-on-release using apt-get?"):
        show("ACTION REQUIRED", f"Install {package} later to enable clipboard copying.")
        return
    try:
        run(["sudo", "apt-get", "update"], timeout=None)
        run(["sudo", "apt-get", "install", package], timeout=None)
    except (SetupError, OSError) as error:
        show("ACTION REQUIRED", f"Clipboard setup failed: {error} Install {package} later.")


def save_login(root, username, tenant):
    directory = root / "config"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "client.local.json"
    descriptor, temporary = tempfile.mkstemp(prefix=".client-", dir=directory)
    try:
        with os.fdopen(descriptor, "w") as output:
            os.fchmod(output.fileno(), 0o600)
            json.dump(
                {
                    "username": username,
                    "tenant": tenant,
                    "endpoint": ENDPOINT,
                    "mode": "realistic",
                },
                output,
                indent=2,
            )
            output.write("\n")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return path


def validate_venv(root):
    target = root / ".venv"
    if target.is_symlink():
        raise SetupError(
            "Refusing to remove a symlinked .venv. Remove it manually after reviewing its target."
        )
    if target.exists() and (
        not target.is_dir() or not (target / "pyvenv.cfg").is_file()
    ):
        raise SetupError(
            "Existing .venv is not a recognized Python environment; no removal performed."
        )
    return target


def check_no_running_cli(root):
    result = run(["ps", "-axo", "command="], capture=True)
    for line in result.stdout.splitlines():
        # Do not print command lines: other processes may contain credentials.
        if str(root / ".venv/bin/omnicloud-cli") in line or (
            str(root / ".venv/bin/python") in line
            and ("omnicloud_cli" in line or "omnicloud-cli" in line)
        ):
            raise SetupError(
                "Close the OmniCloud CLI from this checkout before uninstalling. No processes were stopped."
            )


def uninstall(root):
    target = validate_venv(root)
    if not target.exists():
        print("No OmniCloud CLI environment found in this checkout.")
        return
    check_no_running_cli(root)
    print(f"Remove the OmniCloud CLI environment at {target}.")
    if input("Type UNINSTALL to proceed: ").strip() != "UNINSTALL":
        raise SetupError("Uninstall cancelled; nothing was removed.")
    shutil.rmtree(validate_venv(root))
    print("OmniCloud CLI environment removed.")


def main(argv=None):
    arguments = sys.argv[1:] if argv is None else argv
    if os.geteuid() == 0:
        raise SetupError("Run setup as your normal user, without sudo.")
    if not sys.stdin.isatty():
        raise SetupError("Run setup in an interactive terminal.")
    os.umask(0o077)
    banner(uninstall=arguments == ["--uninstall"])
    step(1, "Check platform")
    name, release = system()
    show("OK", f"{name} platform supported")
    if arguments == ["--uninstall"]:
        uninstall(ROOT)
        return
    if arguments:
        raise SetupError("Unknown setup option.")
    step(2, "Install OmniCloud CLI")
    cli = install_cli(ROOT)
    install_clipboard(name, release)
    print("Your first command opens public Keycloak device sign-in.")
    os.execve(str(cli), [str(cli), "--endpoint", ENDPOINT], dict(os.environ))


if __name__ == "__main__":
    try:
        main()
    except (SetupError, KeyboardInterrupt, EOFError, OSError) as error:
        show(
            "ERROR",
            f"{str(error).rstrip(chr(46)) or 'Interrupted'}. Rerun the same command to resume.",
            error=True,
        )
        sys.exit(1)
