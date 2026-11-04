# Getting started

:::caution Release-candidate workflow
This guide has not yet passed the required end-to-end flatsat validation. Do
not publish it as an available pilot workflow until that validation succeeds.
:::

This guide takes you from a new workstation to a completed workload. You will
install `cc-cli`, sign in to OmniCloud, start a small program on the flatsat,
and read its logs.

The current controlled pilot uses a ground-based flatsat. The same application
interfaces are intended for flight environments, but a run in this pilot is
not evidence that code ran in orbit.

## Before you begin

This documentation assumes that pilot onboarding is complete. You should have:

- your OmniCloud username and password;
- your Tenant ID, which identifies your organization's isolated workspace;
- access to the `omnisat-public` GitHub repository;
- Python 3.12 or newer and Git on your workstation; and
- the network connection supplied for the pilot.

This documentation tracks `cc-cli` 0.1.0 and the current controlled-pilot API.
Use the client from the same repository revision as the documentation. When
reporting a problem, include the revision and tool versions printed by:

```bash
git rev-parse --short HEAD
python3 --version
git --version
```

Network access is still being finalized and may require a VPN. If your
onboarding information does not explain how to reach `api.dphi.space`, contact
[software@dphispace.com](mailto:software@dphispace.com) before continuing.

## Get the repository

Clone the repository over HTTPS:

```bash
git clone https://github.com/DPhi-Space/omnisat-public.git
cd omnisat-public
```

## Install the platform CA

OmniCloud uses its own certificate authority (CA) to secure the gateway and
sign-in service. Your computer must trust the bundled root certificate before
`cc-cli` can connect.

Before installing the certificate, confirm its SHA-256 fingerprint through the
separate channel provided during onboarding:

```text
E1:BD:C0:ED:2F:DF:6D:3C:F8:AB:C0:F4:0C:A7:9A:AA:F0:67:E0:E0:CC:E6:68:0B:DF:7C:CC:E2:9B:75:BD:C2
```

Verify that the file in this repository has the expected fingerprint:

```bash
openssl x509 -in certs/omnicloud-platform-root-ca.crt -noout -fingerprint -sha256
```

For a local CLI session, you can select the verified CA without changing system
trust. Run from this repository root after installing the client:

```bash
SSL_CERT_FILE="$PWD/certs/omnicloud-platform-root-ca.crt" cc-cli YOUR_USERNAME YOUR_TENANT_ID
```

This keeps certificate and hostname verification enabled. It is also useful when
Conda or a virtual environment uses a different trust store from your system.
For repeated use, export `SSL_CERT_FILE` in that terminal before starting the CLI.
The bundled certificate must match the target cluster's current CA; an old root
cannot verify certificates issued after a cluster CA replacement.

On Arch Linux, install it into the system trust store:

```bash
sudo install -Dm0644 certs/omnicloud-platform-root-ca.crt \
  /etc/ca-certificates/trust-source/anchors/omnicloud-platform-root-ca.crt
sudo update-ca-trust
```

On Debian or Ubuntu:

```bash
sudo install -Dm0644 certs/omnicloud-platform-root-ca.crt \
  /usr/local/share/ca-certificates/omnicloud-platform-root-ca.crt
sudo update-ca-certificates
```

On macOS, open **Keychain Access**, import
`certs/omnicloud-platform-root-ca.crt` into the System keychain, and set the
certificate to **Always Trust** only after verifying the fingerprint.

Other Linux distributions use different trust-store tools. Follow the
distribution's instructions for adding a local root CA. Do not use
`--insecure` for a normal OmniCloud connection.

Installing a root CA changes certificate trust for the whole workstation. Use
the approved pilot workstation or profile, verify the fingerprint first, and
remove the root only when pilot support instructs you to do so.

## Install `cc-cli`

Create an isolated Python environment so the pilot client does not alter your
system Python packages:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e .
cc-cli --help
```

If `python3 --version` reports an older version or creation of `.venv` fails,
install Python 3.12 or newer and your operating system's Python `venv` support,
then repeat these commands. Contact support if onboarding did not provide a
supported Python installation path.

On macOS and Linux, run `source .venv/bin/activate` in each new terminal before
using `cc-cli`. The package is installed from this repository and is not
published to PyPI.

## Sign in

This flow uses direct access with no `gsm_url` configured. If onboarding supplies
a Ground Station Manager URL, follow the [gateway configuration and queue
instructions](reference/cc-cli.md#ground-station-manager); gateway sessions
authenticate when queued work can dispatch.

Start the interactive client with the username and Tenant ID supplied during
onboarding. Do not type the angle brackets shown below.

```bash
cc-cli YOUR_USERNAME YOUR_TENANT_ID
Password:
```

After authentication, you should see:

```text
Connected. Type help for commands, or quit to exit.
cc-cli>
```

The client keeps this authenticated session until you enter `quit` or press
Ctrl-D. Type `help` at any time. Restart the client after changing your
computer's trust store.

## Run your first workload

In the interactive client, submit the included example:

```text
cc-cli> run create docs/examples/minimal-workload.yaml --idempotency-key first-run-001
```

An **idempotency key** identifies this request. If the connection fails before
you receive a result, repeat the same command with the same key. This allows
OmniCloud to return the original request instead of starting duplicate work.

The response contains a **Run ID**, an identifier similar to
`01J...`. OmniCloud has accepted the run, but the program might not have started
yet. Copy that ID into the next command:

```text
cc-cli> run wait YOUR_RUN_ID
```

The run normally moves from `Pending` to `Running` and then `Succeeded`.
`run wait` observes the run; it does not stop the run if the command times out.
After it succeeds, read the program's output:

```text
cc-cli> run logs YOUR_RUN_ID
```

Look for:

```text
OmniCloud workload completed
```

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

## Use `cc-cli` in automation

After learning the interactive client, you can run one command at a time from
your normal shell. Supply the password through the environment instead of a
command argument, and use `--json` for machine-readable output:

```bash
export KEYCLOAK_PASSWORD="$(python -c 'import getpass; print(getpass.getpass("Password: "))')"
cc-cli YOUR_USERNAME YOUR_TENANT_ID --json run list
unset KEYCLOAK_PASSWORD
```

This prompts without placing the password itself in shell history. For regular
automation, inject `KEYCLOAK_PASSWORD` with your approved secret-management
tool. Never store it in source control. See the
[`cc-cli` reference](reference/cc-cli.md) for exit codes and scripting details.

## CA rotation

When OmniCloud announces a CA rotation, verify and install the replacement root
before the announced cutover. Keep the current root installed until OmniCloud
confirms it can be removed.
