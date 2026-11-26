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

You need an approved public OmniCloud account, access to this repository,
and Python 3.12 or newer with Git on your workstation.

## Get the repository

Clone the repository:

```bash
git clone https://github.com/DPhi-Space/omnisat-public.git
cd omnisat-public/
```

## Install and sign in

Run setup from the checkout, as your normal user:

```bash
bash scripts/setup.sh
```

Or install in a virtual environment:

```bash
python3 -m venv .venv
.venv/bin/pip install .
./run.sh
```

The CLI uses the public Ground endpoint at
`https://ground.public.dphispace.com`. On the first authenticated command,
open the verification URL shown by the CLI and enter its code. Sign in on
`login.public.dphispace.com` using your approved account. The CLI will resume
when approval is complete.

```mermaid
flowchart LR
    CLI["OmniCloud CLI"] -->|"Device sign-in"| Public["Public Keycloak"]
    CLI -->|"Authenticated commands"| GSM["Ground service manager"]
    GSM -->|"Signed assertion"| Thor["Thor Keycloak"]
    GSM -->|"Requests as the linked user"| API["Onboard API"]
```

**Diagram in words:** The CLI signs in through public Keycloak and sends
commands to GSM. GSM exchanges a signed assertion through Thor Keycloak and
calls the onboard API as the linked user.

To run a DEV command, use `omnicloud-cli --dev workload list`. To revoke your
saved session or switch accounts, run `omnicloud-cli logout`.

To remove the CLI installed by setup, run `bash scripts/setup.sh --uninstall`
and confirm. This removes the checkout's `.venv` only. Run `./run.sh logout`
first if you also want to revoke your saved public sign-in.

## Run your first workload

In the interactive client, submit the included example:

```text
dphi> run create docs/examples/minimal-workload.yaml --idempotency-key first-run-001
```

An **idempotency key** identifies this request. If the connection fails before
you receive a result, repeat the same command with the same key. Within the
idempotency retention window, a retry can return the original acceptance receipt
with the same Run ID, even if the run has already finished.

The acceptance receipt contains a **Run ID**. Its phase can still show `Pending`
on a retry after the run has finished. Copy the ID to check the current state
or wait for the run to finish.

<RunAccepted />

The values above are fictional. Use the Run ID from your own response:

```text
dphi> run get YOUR_RUN_ID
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

Approve device sign-in on this machine before running unattended commands.
The CLI refreshes the saved session in each process. When approval is needed,
the verification URL and device code appear on stderr. Use `--json` for
machine-readable output.

```bash
omnicloud-cli --json run list
```

See the [`omnicloud-cli` reference](reference/omnicloud-cli.md) for exit codes
and scripting details.
