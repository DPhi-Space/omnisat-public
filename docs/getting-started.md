# Getting started

import RunAccepted from './_partials/cli-output/_run-accepted.md';
import RunWait from './_partials/cli-output/_run-wait.md';
import RunLogs from './_partials/cli-output/_run-logs.md';

This guide takes you from a new workstation to a completed workload. You will
install `omnicloud-cli`, sign in to OmniCloud, start a small program on the flatsat,
and read its logs.

The current flatsat is a ground-based environment for developing and testing
space applications. See [Space environment and simulation](concepts/space-environment.md)
for how communication, imaging, and shared spacecraft resources are modeled.

:::danger Volatile test environment — retrieve important data
Treat the current flatsat as a volatile development and test environment, not
reliable storage. Keep independent copies of important input and test data, and
retrieve output and downlink files promptly. Data may be lost during resets,
maintenance, or updates. Backups and recovery are not guaranteed.
:::

## Before you begin

This documentation assumes that pilot onboarding is complete. You should have:

- your OmniCloud username and password;
- your Tenant ID, which identifies your organization's isolated workspace;
- access to the `omnisat-public` GitHub repository;
- Python 3.12 or newer and Git on your workstation; and
- an email address approved by DPhi for Cloudflare device enrollment, or the
  alternative VPN/network connection supplied for your pilot.

This documentation tracks `omnicloud-cli` 0.1.0 and the current controlled-pilot API.
Use the client from the same repository revision as the documentation. When
reporting a problem, include the revision and tool versions printed by:

```bash
git rev-parse --short HEAD
python3 --version
git --version
```

Connect to Cloudflare One Client (WARP), or the alternative VPN supplied for your
pilot, before starting the CLI. All workstation access goes
through the OmniCloud service, whose address we configure during
onboarding. You do not need to enter a server address. For connection problems,
contact [software@dphispace.com](mailto:software@dphispace.com).

## Get the repository

Clone the repository:

```bash
git clone https://github.com/DPhi-Space/omnisat-public.git
cd omnisat-public/
```

## Guided client setup (macOS, Ubuntu, Debian and Arch Linux including Omarchy)

After cloning the repository, run this command **as your normal user**, without
putting `sudo` in front:

```bash
bash scripts/setup.sh
```

The guided setup installs Cloudflare One Client and `omnicloud-cli`, verifies the
bundled platform certificate, checks ground access, and launches an interactive
CLI session. It shows installation actions before requesting administrator
approval. Existing Cloudflare installations are reused without automatic upgrades.
The script supports Intel and ARM64 machines on macOS, Ubuntu, Debian and Arch Linux (including Omarchy), subject
to the vendor package's availability for your release and architecture.

DPhi must first approve your enrollment email and provide your **OmniCloud
username, password and Tenant ID**. These are two separate logins:

1. Review Cloudflare's terms when prompted. Setup starts enrollment into the
   **`dphispace`** organization, so you do not need to enter a team name.
2. Complete Cloudflare authentication in your browser using your approved email.
   Allow the browser to **Open Link** in Cloudflare One Client to finish enrollment.
   If enrollment is denied, contact [software@dphispace.com](mailto:software@dphispace.com).
3. Return to the terminal. Setup verifies enrollment and connection, installs the
   CLI in `.venv`, then asks for your OmniCloud username and Tenant ID.
4. Enter your OmniCloud password only at the CLI's masked password prompt.
   Try `storage list` to check authenticated access.

Setup saves your username, Tenant ID, and endpoint in gitignored
`config/client.local.json`, readable and writable only by your user. It saves
`mode: realistic`, so setup and every subsequent launch start in **REAL** and
wait for communication windows. Passwords and authentication tokens are never
saved in this file; enter your password at the CLI's masked prompt.

To launch again, run:

```bash
./run.sh
```

The launcher works from another directory too: use the full path to `run.sh`.
It forwards CLI arguments, for example `./run.sh --request-timeout 60`.
Rerunning setup explicitly replaces the saved username and tenant with the newly
entered pair. This is one saved login per checkout.

Use `mode` to display the selected mode, `mode dev` for DEV, or `mode real` to
return to REAL. `mode realistic` also works. These commands are portable,
including on macOS; Ctrl-Space is an optional Linux convenience. DEV access still
requires operator permission. Changes affect only subsequent submissions in the
current session and are not saved for the next launch.

In the full-screen CLI, drag within Commands or Responses to highlight text and
release to copy it. A drag stays within its starting pane. Scroll with the wheel
or drag to the top/bottom edge to scroll slowly. Escape cancels without copying;
resizing also cancels. Only the selected pane freezes during a drag; operations
and the status footer continue updating. A click alone leaves the clipboard alone.
Setup offers missing `wl-clipboard` (Wayland) or `xclip` (X11) installation on Linux
through its package-manager approval prompts. macOS uses built-in `pbcopy`.
Headless sessions can select text, but copying requires a desktop clipboard service.

The installed CLI adds its approved bundled certificate to normal public trust
on macOS and Linux. Direct launches work without a wrapper, Keychain changes,
or certificate environment variables. Linux system-wide CA installation is
optional, for other tools such as curl.

WARP provides **OmniCloud access only**, for customers and staff. The centrally
managed device profile must use **Traffic only** (`TunnelOnly`) mode, with IP
routes limited to the ground service and required Cloudflare client infrastructure.
Existing workstation DNS and unrelated traffic remain under your normal network
configuration. Setup checks the effective mode and stops if it differs; contact
DPhi support rather than overriding managed settings.

Before starting or connecting WARP, setup inspects existing IPv4 routes. If a local
or VPN route includes `192.168.50.250`, it warns that WARP may redirect access to a
local device. You can explicitly continue or cancel and contact support. Already
connected WARP clients may also explain an overlap. No response to an IP probe
would prove that the address is unused. This check cannot guarantee compatibility
with every VPN or corporate network.

After enrollment, setup queries your configured DNS for `ground.dphispace.com`
using `dig`, independently of `/etc/hosts`, and requires `192.168.50.250`. On Linux,
it offers installation of `dnsutils` (Ubuntu/Debian) or `bind` (Arch) if needed;
macOS includes `dig`. DNS failure or an unexpected address stops setup with a
support message. There is no hosts-file workaround. Networks that reject DNS
answers containing private addresses need support review.

A setup rerun offers removal of an exact, unchanged installer-owned legacy hosts
entry only after DNS succeeds independently. Administrator-owned and modified
entries are preserved; conflicting mappings require manual review. Setup then
checks the system hostname resolution, verified TLS and ground readiness.
Publishing the DNS record does not publish a public HTTPS endpoint: the service
still requires private WARP connectivity and OmniCloud authentication.

Operators must complete the [access-only rollout](operations/access-only-rollout.md)
before distributing this setup revision.

On Ubuntu/Debian, setup offers apt installation of missing Python and venv support
and uses [Cloudflare's signed package repository](https://pkg.cloudflareclient.com/).
Python must be **3.12 or newer**. If your distribution's default Python is older
(for example, Ubuntu 22.04 or Debian 12), install a supported Python with venv
support before rerunning setup; the script does not add third-party Python repositories.

On macOS, setup preconfigures the **dphispace** team before opening Cloudflare,
so you do not need to type the team name. After you accept Cloudflare's terms,
setup offers to write its organization configuration with administrator approval.
Browser sign-in and macOS network-extension/VPN approvals still require your
interaction. Existing dphispace settings and enrollment are reused; configuration
or enrollment for another organization is preserved and setup stops for review.
Rerunning setup does not overwrite existing settings. Full uninstall removes our
configuration only if its ownership marker and contents are unchanged; the
Cloudflare vendor uninstaller separately controls removal of the application
and its settings. Clean-machine macOS validation remains outstanding.

On macOS, setup uses **Homebrew only if it is already installed**. Without it,
setup opens the official Python or Cloudflare installation guide as needed.
Complete that installation, open a new terminal if necessary, and rerun the same
setup command. Homebrew itself is never installed automatically.

You can safely rerun setup after interruption. If an existing Cloudflare
registration belongs to another organization, setup stops without replacing it.
Other VPNs are not disabled automatically; if ground cannot be reached or transfers
stall while another VPN is active, contact pilot support about the network path.
Browser authentication and OS approval cannot be completed unattended.

On supported Linux distributions, setup uses Cloudflare's browser enrollment.
Complete email authentication and allow **Open Cloudflare One Client** when prompted.
Setup prints the enrollment URL supplied by WARP; use that URL rather than a saved
or bare `/warp` link, which can omit the active enrollment session.

On **WSL**, setup installs a per-user Windows callback bridge under
`%LOCALAPPDATA%\OmniCloud\WslEnrollment`. Open the printed URL in Edge (or another
Windows browser), sign in, and allow the browser's **Open** prompt. The bridge
forwards the callback immediately to the Linux client in the distribution and user
running setup. No developer tools or token copying are required. Setup verifies
registration in `dphispace` before connecting. Finish browser authentication promptly;
callbacks can expire within a minute. If setup reports expiration, rerun it for a
fresh attempt.

The bridge requires Windows interop and Windows PowerShell with permission to
compile a small .NET launcher and register a per-user URL handler. It does not
replace another application's `com.cloudflare.warp` handler or an explicit Windows
default-app selection. If setup reports a conflict, review the association in
Windows Settings; no existing handler is removed automatically. Only one WSL
enrollment can be active per Windows user; abandoned attempts expire after five
minutes. Repeated callbacks during an active attempt are ignored without another
submission or popup. If bridge cleanup fails, setup preserves the verified
enrollment result (or original enrollment error) and reports that any remaining
attempt expires within five minutes. No token copying is needed.
The handler remains installed for future setup attempts and reports an
error if opened without an active attempt. Uninstall removes unchanged,
installer-owned bridge files and registration. WSL-only certificate trust still
does not install certificates into Windows.

On other platforms, if browser handoff times out, setup offers hidden manual
callback entry, retry, or cancellation. Administrator-provisioned `--headless`
service-token enrollment is also available on supported Linux distributions.
The Linux background `warp-svc` service must remain running, independently of the
GUI; setup checks it and offers to start it with sudo if needed. If WSL lacks
systemd, setup reports that separately from incomplete registration.

Setup displays the DPhi artwork when it fits the terminal, or a compact text title
in narrower terminals. Redirected output uses the text title. Python bootstrap
messages may appear first when Python needs installing. Setup displays eight numbered steps with `OK`, `ACTION REQUIRED` and `ERROR`
messages. Package-manager prompts remain visible. Progress output does not animate while you type. Color is optional and can be
disabled with `NO_COLOR=1`; bootstrap requires no formatting package.

On **Arch Linux (including Omarchy)**, setup reuses an installed WARP client or installs the
community-maintained AUR package `cloudflare-warp-bin` using an existing `paru` or
`yay` helper. Review the AUR build files when prompted. The script does not install
an AUR helper automatically. If Python needs installing, setup offers
`sudo pacman -Syu --needed python` and explicitly prompts about the system upgrade.
Arch's Python package includes venv support. Arch-based distributions are recognized
when `/etc/os-release` reports `ID=arch` or includes `arch` as a whitespace-delimited
token in `ID_LIKE` (as Omarchy does).

Windows and other Linux distributions should use the manual instructions below
where applicable and [Cloudflare's enrollment guide](https://developers.cloudflare.com/cloudflare-one/team-and-resources/devices/cloudflare-one-client/deployment/manual-deployment/).
The installer has fixture-based tests; clean-machine validation on macOS and
Ubuntu/Debian is still required before treating automated setup as fully verified.

## Uninstall client setup

Close the OmniCloud CLI, then run from this checkout as your normal user:

```bash
bash scripts/setup.sh --uninstall
```

This is a **full uninstall**, including Cloudflare One Client and this checkout's
`.venv` even if they existed before guided setup. The command lists its removal
scope and asks you to type **`UNINSTALL`** before making changes. Removing WARP
disconnects this device from the pilot; the next setup requires enrollment again.

On Arch Linux (including Omarchy), uninstall removes installed `cloudflare-warp-bin` or
`cloudflare-warp` packages using `pacman -R --nosave`, then cleans WARP enrollment,
settings and logs. Shared dependencies and AUR helpers are retained.

On Ubuntu/Debian, uninstall purges `cloudflare-warp`, removes its local enrollment,
settings and diagnostic logs, and removes the standard Cloudflare apt source and
signing key when that key is not referenced by another repository. Custom apt
entries and symlinked cleanup targets require manual review. On macOS, it uses
Homebrew's cask uninstall with `--zap` when managed by Homebrew, otherwise
Cloudflare's bundled vendor uninstaller. OS administrator approval may be required.

The repository, bundled certificate, your local files, system Python, Homebrew
and shared dependencies are kept. The saved login in `config/client.local.json` is
also retained. To remove that login manually, delete `config/client.local.json`
from this checkout. The Linux system-trust CA is retained during uninstall. Remove it separately only
when pilot support instructs you to do so; manually installed certificates also
require separate management.
Remote Cloudflare device/user records, OmniCloud accounts and stored tenant data
are not deleted. An administrator can remove stale Cloudflare device records later.

Uninstall refuses a running CLI from this checkout, a symlinked/unrecognized
`.venv`, and unknown repository configuration. If package removal fails, it stops
before removing the CLI environment or residual enrollment data. Rerun the same
command after resolving the reported problem. Uninstall never installs missing
dependencies just to remove the client.

The same platform restrictions apply as for installation: macOS, Ubuntu, Debian
and Arch Linux (including Omarchy). Other distributions require their native package removal tools. Test the actual
install/uninstall cycle on a supported test machine or VM before relying on it.

## Install the platform CA

Use the certificate trust instructions supplied for your service endpoint.
For a deployment using the bundled platform certificate authority (CA), follow
the instructions below. Your computer must trust the bundled root certificate before
`omnicloud-cli` can connect.

The bundled certificate currently belongs to the `thor-devkit-stable`
environment, including `ground.dphispace.com`. Other deployments may use a
different CA. Its SHA-256 fingerprint is:

```text
AD:06:E6:9E:53:D1:6A:3B:3C:EA:B2:77:AF:69:CB:48:84:4C:D5:CB:5B:A9:74:0A:21:CC:07:F8:E2:55:A4:FF
```

Confirm this fingerprint through the onboarding channel, then verify the file:

```bash
openssl x509 -in certs/omnicloud-platform-root-ca.crt -noout -fingerprint -sha256
```

The CLI includes this approved CA and adds it to Python's normal public trust
store on every supported OS. After installation, launch directly:

```bash
.venv/bin/omnicloud-cli YOUR_USERNAME YOUR_TENANT_ID --dev
```

No wrapper or `SSL_CERT_FILE` setting is required. To put the installed command
on PATH for a terminal session, run `source .venv/bin/activate` first. Setup also
prints an absolute invocation that works from other directories.

For another environment with a different approved CA, `OMNICLOUD_CA_FILE` adds
that certificate to the normal trust store for the CLI:

```bash
OMNICLOUD_CA_FILE=/absolute/path/to/approved-ca.crt \
  omnicloud-cli YOUR_USERNAME YOUR_TENANT_ID --endpoint https://YOUR_ENDPOINT
```

The CLI continues to honor an existing `SSL_CERT_FILE`, but Python treats it as
a replacement default bundle. Prefer `OMNICLOUD_CA_FILE` when adding trust.
The following system-wide installation steps are optional for other tools.

On **Arch Linux**, install it into the system trust store:

```bash
sudo install -Dm0644 certs/omnicloud-platform-root-ca.crt \
  /etc/ca-certificates/trust-source/anchors/omnicloud-platform-root-ca.crt
sudo update-ca-trust
```

On **Debian** or  **Ubuntu**:

```bash
sudo install -Dm0644 certs/omnicloud-platform-root-ca.crt \
  /usr/local/share/ca-certificates/omnicloud-platform-root-ca.crt
sudo update-ca-certificates
```

On **macOS**, no Keychain import is required for the CLI. Other applications may
use their own trust stores; follow their guidance if they also need this CA.

Other Linux distributions use different trust-store tools. Follow the
distribution's instructions for adding a local root CA. Do not use
`--insecure` for a normal OmniCloud connection.

Installing a root CA changes certificate trust for the whole workstation. Use
the approved pilot workstation or profile, verify the fingerprint first, and
remove the root only when pilot support instructs you to do so.

## Install `omnicloud-cli`

Create an isolated Python environment so the pilot client does not alter your
system Python packages:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e .
omnicloud-cli --help
```

If `python3 --version` reports an older version or creation of `.venv` fails,
install Python 3.12 or newer and your operating system's Python `venv` support,
then repeat these commands.

On macOS and Linux, run `source .venv/bin/activate` in each new terminal before
using `omnicloud-cli`. The package is installed from this repository and is not
published to PyPI.

## Sign in

Your CLI connects to a ground endpoint configured during onboarding. That
endpoint forwards your requests to the onboard system, where your username and
password are checked and your workloads run. In this pilot, the onboard system
runs on the ground-based flatsat.

```mermaid
flowchart LR
    A["Your computer<br/>omnicloud-cli"] <-->|"VPN / HTTPS"| B["Ground endpoint"]
    B <-->|"Communication link"| C["Onboard system<br/>Sign-in and workloads"]
```

**Diagram in words:** the CLI on your computer reaches the ground endpoint over
VPN or HTTPS; the ground endpoint communicates with the onboard system for sign-in and workloads.

The CLI signs in through Ground independently of satellite connectivity.
By default, onboard commands then wait for a satellite communication link.
The footer calls this **REALISTIC** mode. **DEV** mode skips that wait for
development; use it only when your onboarding instructions tell you to.

Start the CLI with your username and Tenant ID:

```bash
omnicloud-cli YOUR_USERNAME YOUR_TENANT_ID
```

Enter your password at the masked prompt. After sign-in, the `dphi>` workspace
opens. Commands, uplinks, and downlinks have independent queues, with one active
operation each. You can keep entering operations while others wait. Each captures
the mode selected when submitted; changing mode affects subsequent submissions.
Wait for successful completion before submitting dependent work. The footer
shows communication status and all three queue states.
See [connection and queue behavior](reference/omnicloud-cli.md#connection-settings).

Type `help` at any time. The [storage help example](reference/cli-output.md#command-help)
shows how command-specific help is displayed.

:::warning
Pending commands exist only in this CLI session and are
discarded on exit.
:::

## Run your first workload

In the interactive client, submit the included example:

```text
dphi> run create docs/examples/minimal-workload.yaml --idempotency-key first-run-001
```

An **idempotency key** identifies this request. If the connection fails before
you receive a result, repeat the same command with the same key. This allows
OmniCloud to return the original request instead of starting duplicate work.

The response contains a **Run ID**, an identifier similar to
`01J...`. OmniCloud has accepted the run, but the program might not have started
yet. Copy that ID into the next command:

<RunAccepted />

The values above are fictional. Use the Run ID from your own response:

```text
dphi> run wait YOUR_RUN_ID
```

The run normally moves from `Pending` to `Running` and then `Succeeded`.

<RunWait />

`run wait` observes the run; it does not stop the run if the command times out.
After it succeeds, read the program's output:

```text
dphi> run logs YOUR_RUN_ID
```

Look for `OmniCloud workload completed`. The CLI prefixes the program's message
with its timestamp and component name, as in this example:

<RunLogs />

You have now completed the basic OmniCloud loop: submit work, observe its
state, and inspect its result.

## What you submitted

Open `docs/examples/minimal-workload.yaml` in a text editor:

```yaml
spec:
  components:
    - name: hello
      mode: job
      image: registry.dphi.space/base/pytorch:25.08-py3
      command: ["sh", "-c", "echo OmniCloud workload completed"]
```

The file is a workload specification written in YAML:

- `components` lists the programs that run together.
- `name` identifies this component in status and logs.
- `mode: job` means the program should finish.
- `image` identifies the packaged software environment.
- `command` is the process that runs inside that image.

Continue with [Workloads](guides/workloads.md) to create your own run, or learn
the [workload lifecycle](concepts/workload-lifecycle.md) first.

## Use `omnicloud-cli` in automation

After learning the interactive client, you can run one command at a time from
your normal shell. Supply the password through the environment instead of a
command argument, and use `--json` for machine-readable output:

```bash
export KEYCLOAK_PASSWORD="$(python -c 'import getpass; print(getpass.getpass("Password: "))')"
omnicloud-cli YOUR_USERNAME YOUR_TENANT_ID --json run list
unset KEYCLOAK_PASSWORD
```

This prompts without placing the password itself in shell history. For regular
automation, inject `KEYCLOAK_PASSWORD` with your approved secret-management
tool. Never store it in source control. See the
[`omnicloud-cli` reference](reference/omnicloud-cli.md) for exit codes and scripting details.

## CA rotation

When OmniCloud announces a CA rotation, verify and install the replacement root
before the announced cutover. Keep the current root installed until OmniCloud
confirms it can be removed.


### Manual Ubuntu WSL setup acceptance check

On a pilot-approved WSL test machine, run guided setup and approve the Linux CA
installation. Confirm the numbered steps are readable. Complete browser
authentication and allow the desktop-app handoff. Confirm that setup verifies
`dphispace`, reports WARP connected, verifies HTTPS readiness and launches the CLI.
Close the CLI and test repeat login in a fresh terminal. Rerun setup to check CA
and registration reuse. Test cancellation and enrollment timeout recovery.
