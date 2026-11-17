"""Interactive client onboarding. Imported by fixture tests without side effects."""

import fcntl
import getpass
import hashlib
import importlib.util
import ipaddress
import json
import os
import platform
import plistlib
import re
import shlex
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import warnings
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
TEAM = "dphispace"
ENDPOINT = "https://ground.dphispace.com"
CA_SHA256 = "ad06e69e53d16a3b3ceab277af69cb48844cd5cb5ba9740a21cc07f8e255a4ff"
PYTHON_GUIDE = "https://www.python.org/downloads/macos/"
WARP_GUIDE = "https://developers.cloudflare.com/cloudflare-one/team-and-resources/devices/cloudflare-one-client/deployment/manual-deployment/"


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
    show("STEP", f"{number}/8 — {message}")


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
        # Registration output may contain identity or authentication details.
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


def install_warp(name, release):
    if shutil.which("warp-cli"):
        show("OK", "Using the existing Cloudflare client; no upgrade requested.")
        return
    if name == "Linux" and is_arch(release):
        helper = shutil.which("paru") or shutil.which("yay")
        if not helper:
            raise SetupError(
                "Install an AUR helper (paru or yay), review cloudflare-warp-bin, then rerun setup. No helper was installed automatically."
            )
        if not ask(
            "Install community-maintained AUR package cloudflare-warp-bin? Review the build files when the helper prompts."
        ):
            raise SetupError("Installation declined.")
        run([helper, "-S", "--needed", "cloudflare-warp-bin"], timeout=None)
        run(["sudo", "systemctl", "start", "warp-svc"])
    elif name == "Darwin":
        if not shutil.which("brew"):
            print(
                "Install the stable Cloudflare One Client from the official guide, then rerun setup:"
            )
            print(WARP_GUIDE)
            run(["open", WARP_GUIDE], check=False)
            raise SetupError(
                "Cloudflare client installation is required; Homebrew will not be installed automatically."
            )
        if not ask(
            "Install Cloudflare One Client using brew install --cask cloudflare-warp?"
        ):
            raise SetupError("Installation declined.")
        run(["brew", "install", "--cask", "cloudflare-warp"], timeout=None)
    else:
        codename = release.get("VERSION_CODENAME", "")
        if not re.fullmatch(r"[a-z]+", codename):
            raise SetupError(
                "Cannot determine the distribution codename; use manual installation."
            )
        if not ask(
            "Install Cloudflare's signed apt repository and cloudflare-warp (requires sudo)?"
        ):
            raise SetupError("Installation declined.")
        run(["sudo", "apt-get", "update"], timeout=None)
        run(
            ["sudo", "apt-get", "install", "ca-certificates", "curl", "gnupg"],
            timeout=None,
        )
        with tempfile.TemporaryDirectory(prefix="omnicloud-setup-") as tmp:
            directory = Path(tmp)
            key, keyring, source = (
                directory / n for n in ("key.asc", "key.gpg", "cloudflare-client.list")
            )
            # HTTPS verification remains enabled; never execute downloaded code.
            run(
                [
                    "curl",
                    "--fail",
                    "--show-error",
                    "--silent",
                    "--proto",
                    "=https",
                    "--tlsv1.2",
                    "--max-time",
                    "60",
                    "--output",
                    str(key),
                    "https://pkg.cloudflareclient.com/pubkey.gpg",
                ],
                capture=True,
                timeout=65,
            )
            run(
                ["gpg", "--batch", "--dearmor", "--output", str(keyring), str(key)],
                capture=True,
            )
            source.write_text(
                f"deb [signed-by=/usr/share/keyrings/cloudflare-warp-archive-keyring.gpg] https://pkg.cloudflareclient.com/ {codename} main\n"
            )
            for src, dest in (
                (keyring, "/usr/share/keyrings/cloudflare-warp-archive-keyring.gpg"),
                (source, "/etc/apt/sources.list.d/cloudflare-client.list"),
            ):
                path = Path(dest)
                if path.exists() and path.read_bytes() != src.read_bytes():
                    raise SetupError(
                        f"Existing {dest} differs. Ask your administrator to review it; setup will not overwrite it."
                    )
                run(["sudo", "install", "-m", "0644", str(src), dest])
        run(["sudo", "apt-get", "update"], timeout=None)
        run(["sudo", "apt-get", "install", "cloudflare-warp"], timeout=None)
        run(["sudo", "systemctl", "start", "warp-svc"])
    if not shutil.which("warp-cli"):
        raise SetupError(
            "warp-cli is not on PATH yet. Open a new terminal and rerun setup."
        )


def warp_json(*args):
    result = run(
        ["warp-cli", "--accept-tos", "--json", *args],
        capture=True,
        check=False,
        timeout=10,
    )
    if result.returncode:
        error_text = (result.stdout + result.stderr).lower()
        missing = (
            "missing registration",
            "registration missing",
            "not registered",
            "registration not found",
            "no registration",
        )
        if args == ("registration", "show") and any(
            text in error_text for text in missing
        ):
            return None
        raise SetupError(
            "Cannot communicate with the Cloudflare client. Start the client/service and rerun setup; no enrollment was replaced."
        )
    try:
        return json.loads(result.stdout)
    except ValueError as error:
        raise SetupError(
            "Cloudflare returned an unsupported response. Update it manually or contact support."
        ) from error


def registration_team(value):
    if not isinstance(value, dict):
        raise SetupError(
            "Cannot verify existing Cloudflare registration. No enrollment was replaced."
        )
    # Fail closed for unknown schemas instead of replacing another organization's enrollment.
    account = value.get("account")
    if isinstance(account, dict) and isinstance(account.get("organization"), str):
        return account["organization"].lower()
    for key in ("organization", "team_name", "organization_name"):
        if isinstance(value.get(key), str) and value[key]:
            return value[key].lower()
    raise SetupError(
        "Existing Cloudflare registration does not identify its organization. No enrollment was replaced; contact support."
    )


# This fixed helper runs under the system Python. Secrets arrive over stdin,
# never through command arguments or a user-readable temporary file.
WRITE_MDM = """
import os, sys
payload = sys.stdin.read()
directory = '/var/lib/cloudflare-warp'
os.makedirs(directory, mode=0o700, exist_ok=True)
parent = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
try:
    fd = os.open('mdm.xml', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                 0o600, dir_fd=parent)
    with os.fdopen(fd, 'w') as output:
        output.write(payload)
finally:
    os.close(parent)
"""


def enroll_headless():
    registration = warp_json("registration", "show")
    if registration is not None:
        # Existing enrollment is preserved, including refusal of other teams.
        enroll()
        return
    print(
        "Terminal enrollment requires an administrator-issued service token "
        "allowed by a dphispace Service Auth device-enrollment policy. "
        "This device will have a service identity rather than your email identity."
    )
    if not ask(
        "Configure terminal enrollment? Credentials will remain in root-only "
        "/var/lib/cloudflare-warp/mdm.xml"
    ):
        raise SetupError("Terminal enrollment declined.")
    run(["sudo", "-v"])
    exists = run(
        ["sudo", "test", "-e", "/var/lib/cloudflare-warp/mdm.xml"],
        capture=True,
        check=False,
    )
    if exists.returncode == 1:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                client_id = getpass.getpass(
                    "Service token Client ID (hidden): "
                ).strip()
                secret = getpass.getpass(
                    "Service token Client Secret (hidden): "
                ).strip()
            except getpass.GetPassWarning as error:
                raise SetupError(
                    "An interactive terminal with hidden input is required."
                ) from error
        if not client_id or not secret:
            raise SetupError("Both service-token credentials are required.")
        config = ET.Element("dict")
        for key, value in (
            ("organization", TEAM),
            ("auth_client_id", client_id),
            ("auth_client_secret", secret),
        ):
            ET.SubElement(config, "key").text = key
            ET.SubElement(config, "string").text = value
        ET.SubElement(config, "key").text = "onboarding"
        ET.SubElement(config, "false")
        ET.SubElement(config, "key").text = "auto_connect"
        ET.SubElement(config, "integer").text = "1"
        run(
            ["sudo", "/usr/bin/python3", "-c", WRITE_MDM],
            capture=True,
            input_text=ET.tostring(config, encoding="unicode"),
        )
        client_id = secret = ""
    elif exists.returncode == 0:
        raise SetupError(
            "Existing /var/lib/cloudflare-warp/mdm.xml requires administrator "
            "review; it was not overwritten. Restart warp-svc after reviewing it."
        )
    else:
        raise SetupError("Cannot inspect WARP managed configuration.")
    run(["sudo", "systemctl", "restart", "warp-svc"], capture=True)
    end = time.monotonic() + 120
    while time.monotonic() < end:
        registration = warp_json("registration", "show")
        if registration is not None:
            enroll()
            return
        time.sleep(2)
    raise SetupError(
        "Terminal enrollment incomplete. Ask your administrator to check "
        "the service token and Service Auth enrollment policy. "
        "The root-only configuration was retained for review."
    )


MAC_WARP_APP = Path("/Applications/Cloudflare WARP.app")
MAC_WARP_MDM = Path("/Library/Application Support/Cloudflare/mdm.xml")
MAC_WARP_PROFILE = Path("/Library/Managed Preferences/com.cloudflare.warp.plist")
MAC_WARP_CONFIG = (
    b"<!-- Managed by OmniCloud setup; do not edit for automatic cleanup. -->\n"
    b"<dict>\n  <key>organization</key><string>dphispace</string>\n"
    b"  <key>onboarding</key><false/>\n</dict>\n"
)


def accept_cloudflare_terms():
    print("Review Cloudflare's terms: https://www.cloudflare.com/application/terms/")
    if not ask("Do you agree to Cloudflare's terms to configure the client?"):
        raise SetupError("Cloudflare terms were not accepted.")


def macos_configuration_team(payload):
    try:
        # mdm.xml uses a bare dict; managed preferences can be XML or binary plist.
        if payload.lstrip().startswith(b"bplist") or b"<plist" in payload:
            config = plistlib.loads(payload)
        else:
            root = ET.fromstring(payload)
            if root.tag != "dict":
                raise ValueError
            config = plistlib.loads(
                b'<plist version="1.0">' + ET.tostring(root) + b"</plist>"
            )
        if (
            not isinstance(config, dict)
            or {"configs", "organization_configs"} & config.keys()
        ):
            raise ValueError
        team = config.get("organization")
        if not isinstance(team, str) or not team.strip():
            raise ValueError
        return team.strip().lower()
    except (
        ValueError,
        TypeError,
        ET.ParseError,
        plistlib.InvalidFileException,
    ) as error:
        raise SetupError(
            "Existing Cloudflare configuration is unrecognized; ask its administrator to review it. Nothing was replaced."
        ) from error


def prepare_macos_warp():
    """Called after terms acceptance, before installing or opening the Mac app."""
    configured = False
    for path in (MAC_WARP_MDM, MAC_WARP_PROFILE):
        if path.is_symlink():
            raise SetupError(
                "Cloudflare configuration is symlinked; review it manually. Nothing was replaced."
            )
        if path.exists():
            if not path.is_file():
                raise SetupError(
                    "Cloudflare configuration is not a regular file; review it manually."
                )
            if macos_configuration_team(path.read_bytes()) != TEAM:
                raise SetupError(
                    "Cloudflare configuration belongs to another organization. Keep it and contact its administrator."
                )
            configured = True
    installed_cli = shutil.which("warp-cli")
    if installed_cli or MAC_WARP_APP.exists():
        if not installed_cli:
            raise SetupError(
                "An existing Cloudflare app was found but warp-cli is unavailable. Start the client and check its CLI installation, then rerun setup; nothing was replaced."
            )
        try:
            registration = warp_json("registration", "show")
        except SetupError as error:
            raise SetupError(
                "Cannot inspect the existing Cloudflare registration. Start Cloudflare One Client and rerun setup; nothing was replaced."
            ) from error
        if registration is not None:
            if registration_team(registration) != TEAM:
                raise SetupError(
                    "Cloudflare is registered to another organization. Keep that registration and contact its administrator."
                )
            show("OK", "Existing dphispace registration preserved")
            return False
    if configured:
        show("OK", "Existing dphispace configuration preserved")
        return True
    if not ask(
        "Preconfigure the dphispace team for Cloudflare using sudo? Browser sign-in and macOS network approvals are still required"
    ):
        raise SetupError(
            "Cloudflare team configuration declined; no configuration was installed."
        )
    run(
        [
            "sudo",
            sys.executable,
            str(ROOT / "scripts/setup_client.py"),
            "--manage-macos-warp",
            "add",
        ]
    )
    show("OK", "Cloudflare team preconfigured as dphispace")
    return True


def edit_macos_warp_config(action, path=MAC_WARP_MDM):
    """Fixed-path privileged helper; never overwrite or adopt existing settings."""
    if action not in {"add", "remove"}:
        raise SetupError("Invalid Cloudflare configuration action")
    for ancestor in (path, *path.parents):
        if ancestor.is_symlink():
            raise SetupError("Refusing symlinked Cloudflare configuration")
    if action == "remove":
        if path.is_file() and path.read_bytes() == MAC_WARP_CONFIG:
            path.unlink()
        return
    if path.exists():
        if path.is_file() and macos_configuration_team(path.read_bytes()) == TEAM:
            return
        raise SetupError(
            "Existing Cloudflare configuration requires manual review; nothing was replaced."
        )
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    directory = path.parent.stat()
    if directory.st_uid != os.geteuid() or directory.st_mode & 0o022:
        raise SetupError(
            "Cloudflare configuration directory has unsafe ownership or permissions"
        )
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
    try:
        with os.fdopen(fd, "wb") as target:
            target.write(MAC_WARP_CONFIG)
            target.flush()
            os.fchmod(target.fileno(), 0o644)
            os.fsync(target.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def remove_macos_warp_config():
    if MAC_WARP_MDM.is_symlink():
        raise SetupError(
            "Cloudflare configuration is symlinked; review it before uninstalling."
        )
    if not MAC_WARP_MDM.is_file() or MAC_WARP_MDM.read_bytes() != MAC_WARP_CONFIG:
        return
    run(
        [
            "sudo",
            sys.executable,
            str(ROOT / "scripts/setup_client.py"),
            "--manage-macos-warp",
            "remove",
        ]
    )


def wsl_bridge():
    spec = importlib.util.spec_from_file_location(
        "omnicloud_wsl_enrollment", Path(__file__).with_name("wsl_enrollment.py")
    )
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    return bridge


def manual_enrollment():
    show(
        "ACTION REQUIRED",
        "In your browser, copy the link address of Open Cloudflare One "
        "(starting with com.cloudflare.warp://) and paste it below. "
        "Input is hidden; press Enter without pasting to cancel.",
    )
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            callback = getpass.getpass("Cloudflare callback URL: ").strip()
    except (getpass.GetPassWarning, EOFError):
        raise SetupError(
            "Callback entry requires a terminal with hidden input."
        ) from None
    if not callback:
        raise SetupError("Enrollment cancelled; rerun setup to resume.")
    try:
        parsed = urlsplit(callback)
        valid = (
            parsed.scheme == "com.cloudflare.warp"
            and parsed.netloc == f"{TEAM}.cloudflareaccess.com"
            and parsed.path == "/auth"
            and bool(parsed.query)
            and not parsed.fragment
            and not any(
                character.isspace() or ord(character) < 32 for character in callback
            )
        )
    except ValueError:
        valid = False
    if not valid:
        raise SetupError("Invalid Cloudflare callback URL; rerun setup to retry.")
    run(
        ["warp-cli", "--accept-tos", "registration", "token", callback],
        capture=True,
        timeout=120,
    )
    end = time.monotonic() + 120
    while time.monotonic() < end:
        registration = warp_json("registration", "show")
        if registration is not None:
            return registration
        time.sleep(2)
    return None


def enroll():
    registration = warp_json("registration", "show")
    bridge = wsl_bridge()
    if registration is None and bridge.is_wsl():
        if not ask("Start browser enrollment with the Windows-to-WSL callback bridge?"):
            raise SetupError("Enrollment cancelled; rerun setup to resume.")
        try:
            registration = bridge.enroll(
                lambda: warp_json("registration", "show"), show
            )
        except bridge.BridgeError as error:
            raise SetupError(str(error)) from None
    while registration is None:
        show(
            "ACTION REQUIRED",
            "Complete browser authentication and allow Open Cloudflare One when prompted. Keep the app open until registration finishes.",
        )
        if not ask("Start browser enrollment?"):
            raise SetupError("Enrollment cancelled; rerun setup to resume.")
        result = run(
            ["warp-cli", "--accept-tos", "registration", "new", TEAM],
            capture=True,
            timeout=120,
        )
        for url in bridge.enrollment_urls(result.stdout):
            show(
                "ACTION REQUIRED",
                "Click this enrollment URL or copy it into your browser:",
            )
            print(url, flush=True)
        end = time.monotonic() + 120
        while time.monotonic() < end:
            registration = warp_json("registration", "show")
            if registration is not None:
                break
            time.sleep(2)
        if registration is None and ask(
            "Registration did not finish. Paste the browser callback manually?"
        ):
            registration = manual_enrollment()
        if registration is None and not ask(
            "Registration did not finish. Start fresh browser enrollment?"
        ):
            raise SetupError(
                "Enrollment cancelled; rerun setup to resume. For terminal service-token enrollment, use --headless."
            )
    if registration_team(registration) != TEAM:
        raise SetupError(
            "Cloudflare is registered to another organization. Keep that registration "
            "and contact your administrator."
        )
    verify_warp_policy()
    run(["warp-cli", "--accept-tos", "connect"], capture=True)
    end = time.monotonic() + 60
    while time.monotonic() < end:
        status = warp_json("status")
        if isinstance(status, dict) and status.get("status") == "Connected":
            show("OK", f"Cloudflare enrollment in {TEAM} verified; connected.")
            return
        time.sleep(2)
    raise SetupError(
        "WARP did not connect within 60 seconds. Check the client and other VPNs; setup has not disabled them."
    )


def ensure_warp_service(name):
    if name != "Linux":
        return
    if not shutil.which("systemctl"):
        raise SetupError(
            "WARP service requires systemd. On WSL, enable systemd and restart "
            "Ubuntu before rerunning setup; opening the GUI is not a substitute."
        )
    try:
        active = run(["systemctl", "is-active", "warp-svc"], capture=True, check=False)
        if active.returncode != 0:
            if not ask(
                "WARP background service is unavailable. Start warp-svc using sudo?"
            ):
                raise SetupError(
                    "WARP service startup declined; enrollment has not started."
                )
            run(["sudo", "systemctl", "start", "warp-svc"], capture=True)
            active = run(
                ["systemctl", "is-active", "warp-svc"], capture=True, check=False
            )
            if active.returncode != 0:
                raise SetupError("WARP background service did not become active.")
    except OSError as error:
        raise SetupError(
            "Cannot start the WARP background service; check systemd support."
        ) from error
    except SetupError as error:
        raise SetupError(
            f"WARP service check failed: {error} No enrollment was replaced."
        ) from error
    show(
        "OK",
        "WARP background service is active; the Cloudflare One GUI is not required.",
    )


def verify_ca(path):
    try:
        der = ssl.PEM_cert_to_DER_cert(path.read_text())
    except (OSError, ValueError) as error:
        raise SetupError("Cannot read the bundled platform CA.") from error
    if hashlib.sha256(der).hexdigest() != CA_SHA256:
        raise SetupError(
            "Platform CA fingerprint mismatch. Contact DPhi before continuing."
        )


CA_DEBIAN = Path("/usr/local/share/ca-certificates/omnicloud-platform-root-ca.crt")
CA_ARCH = Path(
    "/etc/ca-certificates/trust-source/anchors/omnicloud-platform-root-ca.crt"
)


def install_ca(ca, name, release):
    verify_ca(ca)
    if name != "Linux":
        return
    target = CA_ARCH if is_arch(release) else CA_DEBIAN
    refresh = "update-ca-trust" if is_arch(release) else "update-ca-certificates"
    if target.is_symlink() or (
        target.exists()
        and (not target.is_file() or target.read_bytes() != ca.read_bytes())
    ):
        raise SetupError(
            f"Existing {target} differs or is a symlink; review it manually."
        )
    if not target.exists():
        if not ask(
            f"Trust the verified OmniCloud CA system-wide by installing {target} using sudo? "
            "In WSL this changes Ubuntu trust only, not Windows"
        ):
            show("OK", "System CA installation skipped; CLI uses its bundled CA.")
            return
        run(["sudo", "install", "-Dm0644", str(ca), str(target)])
    # Refresh even on reruns, including recovery from an interrupted refresh.
    run(["sudo", refresh])
    show(
        "OK", "OmniCloud CA installed in Linux system trust. Uninstall retains this CA."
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
    action = (
        f"sudo pacman -Syu --needed {package} (includes a system upgrade)"
        if is_arch(release)
        else f"sudo apt-get update and sudo apt-get install {package}"
    )
    if not ask(f"Install {package} for copy-on-release using {action}?"):
        show("ACTION REQUIRED", f"Install {package} later to enable clipboard copying.")
        return
    if is_arch(release):
        run(["sudo", "pacman", "-Syu", "--needed", package], timeout=None)
    else:
        run(["sudo", "apt-get", "update"], timeout=None)
        run(["sudo", "apt-get", "install", package], timeout=None)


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


def check_ground(ca):
    context = ssl.create_default_context()
    context.load_verify_locations(cafile=str(ca))
    # Ignore proxy environment settings, as the CLI does; verify the included pilot endpoint.
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context)
    )
    try:
        with opener.open(ENDPOINT + "/health/ready", timeout=10) as response:
            if (
                response.status != 200
                or json.loads(response.read(65536)).get("status") != "ok"
            ):
                raise SetupError(
                    "Ground is not ready. Retry later or contact software@dphispace.com."
                )
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        reason = getattr(error, "reason", error)
        if isinstance(reason, ssl.SSLCertVerificationError):
            raise SetupError(
                "Endpoint TLS certificate verification failed. Check the approved platform CA and hostname; do not use --insecure."
            ) from error
        raise SetupError(
            "Cannot verify ground HTTPS readiness. The hostname resolves; Check WARP routing and pilot access. Do not use --insecure."
        ) from error


HOSTS = Path("/etc/hosts")
ENDPOINT_HOST = "ground.dphispace.com"
ENDPOINT_IP = "192.168.50.250"
HOSTS_MARKER = "# omnicloud-cli managed"
HOSTS_ENTRY = f"{ENDPOINT_IP} {ENDPOINT_HOST} {HOSTS_MARKER}"
LEGACY_HOSTS_ENTRY = f"{ENDPOINT_IP} ground-stable.dphi.space {HOSTS_MARKER}"


def hosts_contents(text, action):
    """Only add/remove our exact line. Preserve all administrator-owned text."""
    lines = text.splitlines(keepends=True)
    if action == "remove":
        return "".join(
            line
            for line in lines
            if line.rstrip("\r\n") not in {HOSTS_ENTRY, LEGACY_HOSTS_ENTRY}
        )
    if action != "add":
        raise SetupError("Invalid hosts action")
    found = False
    for line in lines:
        fields = line.split("#", 1)[0].split()
        if ENDPOINT_HOST in fields[1:]:
            if fields[0] != ENDPOINT_IP:
                raise SetupError(
                    f"Conflicting hosts entry for {ENDPOINT_HOST}; review /etc/hosts manually."
                )
            found = True
        if HOSTS_MARKER in line and line.rstrip("\r\n") not in {
            HOSTS_ENTRY,
            LEGACY_HOSTS_ENTRY,
        }:
            raise SetupError(
                "The managed hosts entry was edited; review /etc/hosts manually."
            )
    if found:
        return text
    return (
        text + ("\n" if text and not text.endswith("\n") else "") + HOSTS_ENTRY + "\n"
    )


def edit_hosts(action, path=HOSTS):
    # Keep the file inode, ownership and permissions (also works with mounted hosts).
    with path.open("r+", encoding="utf-8", newline="") as target:
        fcntl.flock(target, fcntl.LOCK_EX)
        original = target.read()
        updated = hosts_contents(original, action)
        if updated != original:
            target.seek(0)
            target.write(updated)
            target.truncate()
            target.flush()
            os.fsync(target.fileno())


def ensure_dns_tools(name, release):
    if shutil.which("dig"):
        return
    if name != "Linux":
        raise SetupError(
            "dig is unavailable. Ask your administrator to restore the macOS DNS utility and rerun setup."
        )
    package = "bind" if is_arch(release) else "dnsutils"
    if not ask(
        f"Install {package} using sudo to verify DNS without editing /etc/hosts?"
    ):
        raise SetupError(
            "DNS verification dependency declined; no hosts entry was added."
        )
    if is_arch(release):
        run(["sudo", "pacman", "-Syu", "--needed", package], timeout=None)
    else:
        run(["sudo", "apt-get", "update"], timeout=None)
        run(["sudo", "apt-get", "install", package], timeout=None)
    if not shutil.which("dig"):
        raise SetupError(
            "dig is still unavailable after installation; contact support."
        )


def dns_addresses():
    """Query configured DNS independently of /etc/hosts, without external resolvers."""
    if not shutil.which("dig"):
        raise SetupError(
            "DNS verification requires dig. Install dnsutils on Ubuntu/Debian or bind on Arch; macOS includes dig. Rerun setup afterward."
        )
    result = run(
        ["dig", "+time=3", "+tries=1", "+short", ENDPOINT_HOST, "A"], capture=True
    )
    addresses = set()
    for line in result.stdout.splitlines():
        try:
            addresses.add(str(ipaddress.IPv4Address(line.strip())))
        except ValueError:
            pass  # CNAME text is not an address.
    if addresses != {ENDPOINT_IP}:
        raise SetupError(
            "Ground DNS did not return the expected service address. Your resolver may reject private addresses, or the DPhi DNS record needs correction. Contact software@dphispace.com; setup has not added a hosts entry."
        )
    return addresses


def configure_hostname():
    original = HOSTS.read_text()
    hosts_contents(original, "add")  # Validate conflicts without writing anything.
    dns_addresses()
    if hosts_contents(original, "remove") != original:
        remove_hostname()
    try:
        addresses = {
            item[4][0]
            for item in socket.getaddrinfo(ENDPOINT_HOST, 443, type=socket.SOCK_STREAM)
        }
    except socket.gaierror as error:
        raise SetupError(
            "Ground hostname does not resolve. Contact software@dphispace.com; no hosts entry was added."
        ) from error
    if addresses != {ENDPOINT_IP}:
        raise SetupError(
            "Ground hostname resolves to an unexpected address. Ask support to review DNS and local hosts entries."
        )
    show("OK", f"Endpoint DNS verified: {ENDPOINT_HOST}")


def verify_warp_policy():
    result = run(["warp-cli", "--accept-tos", "--no-ansi", "settings"], capture=True)
    modes = re.findall(r"\bMode:\s*(\w+)", result.stdout)
    if modes != ["TunnelOnly"]:
        raise SetupError(
            "WARP must use Traffic only mode (TunnelOnly) to preserve your existing DNS. Ask DPhi support to update the device profile or review existing managed settings. Setup will not override your policy."
        )
    show("OK", "WARP Traffic only policy verified; existing DNS preserved")


def overlapping_routes(text, *, macos=False):
    """Find non-default IPv4 routes containing ground; ignore WARP's Linux device."""
    overlaps = []
    if macos:
        routes = []
        for line in text.splitlines():
            fields = line.split()
            if not fields or not re.match(r"^\d", fields[0]):
                continue
            destination, separator, prefix = fields[0].partition("/")
            parts = destination.split(".")
            if len(parts) > 4:
                continue
            cidr = (
                ".".join(parts + ["0"] * (4 - len(parts)))
                + "/"
                + (prefix if separator else str(len(parts) * 8))
            )
            routes.append({"dst": cidr})
    else:
        routes = json.loads(text)
        if not isinstance(routes, list):
            raise ValueError("Unsupported routing response")
    for route in routes:
        destination = route.get("dst", "default")
        if destination == "default" or route.get("dev", "").lower() == "cloudflarewarp":
            continue
        try:
            network = ipaddress.IPv4Network(destination, strict=False)
        except ValueError:
            continue
        if network.prefixlen and ipaddress.IPv4Address(ENDPOINT_IP) in network:
            overlaps.append(str(network))
    return sorted(set(overlaps))


def check_network_overlap(name):
    command = (
        ["netstat", "-rn", "-f", "inet"]
        if name == "Darwin"
        else ["ip", "-j", "-4", "route", "show", "table", "all"]
    )
    try:
        result = run(command, capture=True)
        overlaps = overlapping_routes(result.stdout, macos=name == "Darwin")
    except (OSError, ValueError, TypeError, AttributeError, SetupError) as error:
        raise SetupError(
            "Cannot inspect existing network routes. Contact support before connecting WARP."
        ) from error
    if overlaps:
        show(
            "ACTION REQUIRED",
            f"Existing routes ({', '.join(overlaps)}) include OmniCloud's address {ENDPOINT_IP}. WARP may redirect access to a local or VPN device. An existing WARP connection may also explain an overlap.",
        )
        if not ask("Continue despite the possible address conflict?"):
            raise SetupError(
                "Network overlap not accepted; contact software@dphispace.com."
            )


def remove_hostname():
    original = HOSTS.read_text()
    if hosts_contents(original, "remove") == original:
        return
    if ask("Remove the unchanged OmniCloud-managed /etc/hosts entry using sudo?"):
        run(
            [
                "sudo",
                sys.executable,
                str(ROOT / "scripts/setup_client.py"),
                "--manage-hosts",
                "remove",
            ]
        )


def identity(prompt):
    while True:
        value = input(prompt).strip()
        if value and not value.startswith("-") and not any(ord(c) < 32 for c in value):
            return value
        show(
            "ACTION REQUIRED",
            "Enter a nonempty value without control characters or a leading dash.",
        )


APT_SOURCE = Path("/etc/apt/sources.list.d/cloudflare-client.list")
APT_KEY = Path("/usr/share/keyrings/cloudflare-warp-archive-keyring.gpg")
WARP_STATE = Path("/var/lib/cloudflare-warp")
WARP_LOGS = Path("/var/log/cloudflare-warp")
MAC_UNINSTALL = Path(
    "/Applications/Cloudflare WARP.app/Contents/Resources/uninstall.sh"
)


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


def apt_cleanup_files():
    if APT_SOURCE.is_symlink() or APT_KEY.is_symlink():
        raise SetupError(
            "Cloudflare apt files are symlinks; review them manually before uninstalling."
        )
    if APT_SOURCE.exists():
        lines = [
            line.strip()
            for line in APT_SOURCE.read_text().splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        expected = r"deb \[signed-by=/usr/share/keyrings/cloudflare-warp-archive-keyring\.gpg\] https://pkg\.cloudflareclient\.com/? [a-z]+ main"
        if any(not re.fullmatch(expected, line) for line in lines):
            raise SetupError(
                "Cloudflare apt source contains custom entries; review it manually before removing it."
            )
    # Preserve a signing key if another configured repository still references it.
    shared = False
    for directory, pattern in ((Path("/etc/apt/sources.list.d"), "*"),):
        for path in directory.glob(pattern):
            if (
                path != APT_SOURCE
                and path.is_file()
                and str(APT_KEY) in path.read_text(errors="replace")
            ):
                shared = True
    main_source = Path("/etc/apt/sources.list")
    if main_source.exists() and str(APT_KEY) in main_source.read_text(errors="replace"):
        shared = True
    return [APT_SOURCE] + ([] if shared else [APT_KEY])


def arch_warp_packages():
    packages = []
    for name in ("cloudflare-warp-bin", "cloudflare-warp"):
        result = run(["pacman", "-Qq", name], capture=True, check=False)
        if result.returncode == 0:
            if result.stdout.strip() != name:
                raise SetupError(
                    "Unexpected pacman package response; nothing was removed."
                )
            packages.append(name)
        elif result.returncode != 1:
            raise SetupError("Cannot query the pacman database; nothing was removed.")
    return packages


def uninstall(root, name, release=None):
    arch = name == "Linux" and is_arch(release or {})
    packages = arch_warp_packages() if arch else []
    if arch and shutil.which("warp-cli") and not packages:
        raise SetupError(
            "warp-cli is not owned by a recognized Arch WARP package. Review its installation manually; nothing was removed."
        )
    target = validate_venv(root)
    check_no_running_cli(root)
    apt_files = apt_cleanup_files() if name == "Linux" and not arch else []
    for path in (WARP_STATE, WARP_LOGS) if name == "Linux" else ():
        if path.is_symlink():
            raise SetupError(
                f"Refusing to remove symlinked {path}; review it manually."
            )
    print("Full uninstall will disconnect this device and remove:")
    print(f"  - {target} (including an existing CLI installation)")
    if name == "Linux":
        print("  - cloudflare-warp, its enrollment/settings and diagnostic logs")
        if wsl_bridge().is_wsl():
            print(
                "  - unchanged OmniCloud Windows-to-WSL callback bridge files and protocol registration"
            )
        if not arch:
            print("  - the standard Cloudflare apt source and its unshared signing key")
    else:
        print(
            "  - Cloudflare One Client through its vendor uninstaller (including existing enrollment)"
        )
    print(
        "The repository, certificates in the repository, test/data files, Python, Homebrew and shared dependencies are kept."
    )
    print(
        "Saved login config/client.local.json is kept; delete it manually to remove it."
    )
    print(
        "Cloudflare dashboard device/user records and OmniCloud accounts are not deleted."
    )
    if input("Type UNINSTALL to proceed: ").strip() != "UNINSTALL":
        raise SetupError("Uninstall cancelled; nothing was removed.")
    bridge = wsl_bridge()
    try:
        bridge.remove()
    except bridge.BridgeError as error:
        raise SetupError(str(error)) from None
    if shutil.which("warp-cli"):
        # A stopped daemon is fine: package removal must also work offline.
        run(
            ["warp-cli", "--accept-tos", "disconnect"],
            capture=True,
            check=False,
            timeout=10,
        )
    if name == "Darwin":
        remove_macos_warp_config()
    if name == "Linux":
        run(["sudo", "systemctl", "stop", "warp-svc"], capture=True, check=False)
        if arch:
            if packages:
                run(["sudo", "pacman", "-R", "--nosave", *packages], timeout=None)
        else:
            run(["sudo", "apt-get", "purge", "cloudflare-warp"], timeout=None)
        # Do not delete enrollment while a daemon that could recreate it is active.
        active = run(["systemctl", "is-active", "warp-svc"], capture=True, check=False)
        if active.returncode not in (3, 4):
            raise SetupError(
                "Cloudflare daemon remains active; residual data was not removed. Rerun uninstall after stopping it."
            )
        for path in (WARP_STATE, WARP_LOGS):
            if path.exists():
                run(["sudo", "rm", "-r", "--", str(path)])
        for path in apt_files:
            if path.exists():
                run(["sudo", "rm", "--", str(path)])
    elif (
        shutil.which("brew")
        and run(
            ["brew", "list", "--cask", "cloudflare-warp"], capture=True, check=False
        ).returncode
        == 0
    ):
        run(["brew", "uninstall", "--cask", "--zap", "cloudflare-warp"], timeout=None)
    elif MAC_UNINSTALL.is_file():
        run([str(MAC_UNINSTALL)], timeout=None)
    elif shutil.which("warp-cli"):
        raise SetupError(
            "Cannot locate Cloudflare's macOS uninstaller. Use the official removal guide; .venv was preserved."
        )
    remove_hostname()
    if target.exists():
        shutil.rmtree(target)
    print(
        "Uninstall complete. Your next setup will require WARP enrollment and CLI installation again."
    )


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
        uninstall(ROOT, name, release)
        return
    headless = arguments == ["--headless"]
    if arguments and not headless:
        raise SetupError("Unknown argument. Use bash scripts/setup.sh --help.")
    if headless and name != "Linux":
        raise SetupError("Terminal service-token setup currently supports Linux only.")
    ca = ROOT / "certs/omnicloud-platform-root-ca.crt"
    verify_ca(ca)
    print(
        "OmniCloud setup: Cloudflare network login and OmniCloud application login are separate."
    )
    print(
        "DPhi must approve your enrollment email and supply your OmniCloud username and Tenant ID."
    )
    step(2, "Verify and configure certificate trust")
    install_ca(ca, name, release)
    show("OK", "Bundled CA fingerprint verified; CLI trust configured")
    ensure_dns_tools(name, release)
    check_network_overlap(name)
    step(3, "Check Cloudflare installation")
    open_mac_app = False
    if name == "Darwin":
        accept_cloudflare_terms()
        open_mac_app = prepare_macos_warp()
    install_warp(name, release)
    show("OK", "Cloudflare command-line client available")
    step(4, "Check WARP background service")
    ensure_warp_service(name)
    if name == "Darwin":
        if open_mac_app:
            run(["open", "-a", "Cloudflare WARP"])
    else:
        accept_cloudflare_terms()
    step(5, "Enroll and verify Cloudflare identity")
    if headless:
        enroll_headless()
    else:
        enroll()
    step(6, "Install OmniCloud CLI")
    cli = install_cli(ROOT)
    # Verify the same Python/TLS path used by a fresh CLI invocation, without
    # the scoped SSL_CERT_FILE that previously masked missing runtime trust.
    run(
        [
            str(cli.parent / "python"),
            "-c",
            "import os, ssl; os.environ.pop('SSL_CERT_FILE', None); "
            "from omnicloud_cli.command_line import _tls_context; "
            "context = _tls_context(False); "
            "certificate = ssl.PEM_cert_to_DER_cert(open(__import__('sys').argv[1]).read()); "
            "assert certificate in context.get_ca_certs(binary_form=True), "
            "'CLI runtime does not trust the installed platform certificate'",
            str(ca),
        ],
        capture=True,
    )
    show("OK", "OmniCloud CLI installed")
    step(7, "Verify ground HTTPS readiness")
    verify_warp_policy()
    configure_hostname()
    check_ground(ca)
    show("OK", f"Ground ready: {ENDPOINT}")
    install_clipboard(name, release)
    step(8, "Launch OmniCloud CLI")
    username, tenant = identity("OmniCloud username: "), identity("Tenant ID: ")
    config = save_login(ROOT, username, tenant)
    command = [str(cli), "--config", str(config)]
    print(
        "REAL mode waits for communication windows. Enter your application password only at the CLI's masked prompt."
    )
    print(
        "Repeat login in a new terminal with:\n" + shlex.quote(str(ROOT / "run.sh")),
        flush=True,
    )
    environment = dict(os.environ)
    os.execve(str(cli), command, environment)


if __name__ == "__main__":
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "--manage-hosts":
            if os.geteuid() != 0:
                raise SetupError("Hosts changes require administrator approval.")
            edit_hosts(sys.argv[2])
        elif len(sys.argv) == 3 and sys.argv[1] == "--manage-macos-warp":
            if os.geteuid() != 0:
                raise SetupError(
                    "Cloudflare configuration changes require administrator approval."
                )
            edit_macos_warp_config(sys.argv[2])
        else:
            main()
    except (SetupError, KeyboardInterrupt, EOFError, OSError) as error:
        show(
            "ERROR",
            f"{str(error).rstrip(chr(46)) or 'Interrupted'}. Rerun the same command to resume.",
            error=True,
        )
        sys.exit(1)
