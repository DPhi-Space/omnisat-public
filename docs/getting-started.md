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
- the VPN/network connection supplied for the pilot.

This documentation tracks `omnicloud-cli` 0.1.0 and the current controlled-pilot API.
Use the client from the same repository revision as the documentation. When
reporting a problem, include the revision and tool versions printed by:

```bash
git rev-parse --short HEAD
python3 --version
git --version
```

Connect to the supplied VPN before starting the CLI. All workstation access goes
through the OmniCloud service, whose address we configure during
onboarding. You do not need to enter a server address. For connection problems,
contact [software@dphispace.com](mailto:software@dphispace.com).

## Get the repository

Clone the repository:

```bash
git clone https://github.com/DPhi-Space/omnisat-public.git
cd omnisat-public/
```

## Install the platform CA

Use the certificate trust instructions supplied for your service endpoint.
For a deployment using the bundled platform certificate authority (CA), follow
the instructions below. Your computer must trust the bundled root certificate before
`omnicloud-cli` can connect.

The bundled certificate currently belongs to the `thor-devkit-stable`
environment, including `ground-stable.dphi.space`. Other deployments may use a
different CA. Its SHA-256 fingerprint is:

```text
AD:06:E6:9E:53:D1:6A:3B:3C:EA:B2:77:AF:69:CB:48:84:4C:D5:CB:5B:A9:74:0A:21:CC:07:F8:E2:55:A4:FF
```

Confirm this fingerprint through the onboarding channel, then verify the file:

```bash
openssl x509 -in certs/omnicloud-platform-root-ca.crt -noout -fingerprint -sha256
```

For a local CLI session, you can select the verified CA without changing system
trust. Run from this repository root after installing the client:

```bash
SSL_CERT_FILE="$PWD/certs/omnicloud-platform-root-ca.crt" omnicloud-cli YOUR_USERNAME YOUR_TENANT_ID
```

This keeps certificate and hostname verification enabled. It is also useful when
Conda or a virtual environment uses a different trust store from your system.
For repeated use, export `SSL_CERT_FILE` in that terminal before starting the CLI.
The bundled certificate must match the target cluster's current CA; an old root
cannot verify certificates issued after a cluster CA replacement.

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

On **macOS**, open **Keychain Access**, import
`certs/omnicloud-platform-root-ca.crt` into the System keychain, and set the
certificate to **Always Trust** only after verifying the fingerprint.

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

By default, the CLI waits for a satellite communication link before signing in
or sending commands. The footer calls this **REALISTIC** mode. **DEV** mode skips
that wait for development; use it only when your onboarding instructions tell
you to.

Start the CLI with your username and Tenant ID:

```bash
omnicloud-cli YOUR_USERNAME YOUR_TENANT_ID
```

Enter your password at the masked prompt. The `dphi>` workspace opens before
sign-in completes. When you submit your first command, the CLI waits for a
connection, signs you in onboard, and sends the command. You can keep entering
commands while waiting; they stay in your CLI until they can be sent.
The footer shows the mode, communication-link status, and queue state.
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
