# Getting started

import RunAccepted from './_partials/cli-output/_run-accepted.md';
import RunWait from './_partials/cli-output/_run-wait.md';

Your first workload runs in the **OmniCloud test environment**, with
spacecraft behavior simulated by Softsat. You’ll install the OmniCloud client, send a small
workload over a simulated satellite link, watch it run, and read the line it
prints.

## The big picture

**OmniSat** is DPhi Space’s spacecraft in orbit. **OmniCloud** is the application
platform you use to package and run software on OmniSat-compatible compute. An
image packages your program, workload YAML specifies how to start it, and a
Run is one execution. The [OmniCloud programming model](concepts/platform.md#the-programming-model)
shows how these pieces connect to storage and results.

### How your commands travel

On a normal cloud server, a command arrives within milliseconds. A satellite is
further away:

```mermaid
flowchart LR
    You["Your laptop<br/>omnicloud-cli"] --> Ground["DPhi ground<br/>service"]
    Ground --> Relay["Geostationary<br/>relay satellite"]
    Relay --> Sat["OmniSat<br/>OmniCloud runs your program"]
    Sat -.->|results travel back the same way| You
```

**Diagram in words:** your command goes from your laptop to the DPhi ground
service, up to a geostationary relay satellite, and onward to OmniSat. Results
come back the same way.

You don't connect to the satellite directly. The client sends your command to
DPhi's ground service. In orbit, the ground service forwards it over a **real-time
telecom link**: a relay satellite in geostationary orbit, much like the
internet connection on a plane. The relay passes the command to OmniSat, where
it runs. The answer comes back along the same chain.

Every hop adds delay, and the link is not always available. The simulator
reproduces those delays on purpose, so **expect each command to take from a few
seconds to a minute or longer to answer**. That is not a fault. It is how operating a
satellite feels, and it is better to discover it here than in orbit.

### Two modes: REAL and DEV

The client works in one of two modes:

| | **REAL** (real) | **DEV** (development) |
| --- | --- | --- |
| What it simulates | The whole chain above, including link availability and delays | A shortcut that skips most of the link simulation |
| Typical response time | Varies with link availability | Much faster |
| File transfers | Wait for simulated ground-station passes and radio data rates | Go directly |
| Who can use it | Customers authorized for this spacecraft | Authorized customers where DEV is enabled |
| Use it to | See how your software and workflow behave in operation | Iterate quickly while developing |

Both modes act on the **same** workloads, runs, and files. DEV is a faster
path, not a separate sandbox. The same tenant permissions apply in both modes.
This guide uses **REAL**, which is the default.

If your operator is enabling the **SoftSat v2 station profile**, update your
CLI before the switch. The new Ground service rejects incompatible REAL file
requests before creating a transfer ticket. See [Upgrading for station transfers](guides/image-builds-storage.md#real-file-transfers)
for how to check your client and handle interrupted transfers.

:::danger Volatile test environment: keep your own copies
The OmniCloud test environment is a development and test environment, not reliable storage. Data
can be lost during resets, maintenance, or updates, and there are no backups.
Keep your own copies of important inputs and download results promptly.
:::

## Before you begin

You need:

- an OmniCloud account. You receive your sign-in email and initial password
  during onboarding.
- an authenticator app on your phone (for example Google Authenticator,
  Microsoft Authenticator, or 1Password) for the one-time codes.
- macOS, Ubuntu, Debian, or Arch Linux. On Windows, use WSL with Ubuntu.
- Git and Python 3.12 or newer. The setup script offers to install Python if
  it is missing.

## Step 1: Install the client and sign in {#install-and-sign-in}

**What you're doing:** installing `omnicloud-cli`, the command-line client you
use to talk to OmniCloud, and proving who you are.

Get the repository and run the guided setup **as your normal user, not with
`sudo`**:

```bash
git clone https://github.com/DPhi-Space/omnisat-public.git
cd omnisat-public
bash scripts/setup.sh
```

The setup script:

1. **Checks your platform** (operating system and processor type).
2. **Finds Python 3.12+.** If it can't find one, it asks before installing it
   with your package manager.
3. **Creates a private Python environment** in `.venv/` inside the repository
   and installs the client there. The CLI itself is local to this checkout, and the
   `omnicloud-cli` command is **not** added to your `PATH`.
4. **Offers optional clipboard setup** on Ubuntu, Debian, and WSLg when a graphical clipboard is available.
5. **Starts the client straight away.** You don't need to type anything else
   to start it this first time.

### Check the spacecraft

Setup opens Thor Stable. If your operator assigned another spacecraft,
type `exit` before sending a command. Start each session with the assigned
name. For a packaged destination, use `./run.sh --spacecraft NAME`. For an
additional profile supplied by your operator, use the trusted file too.

```bash
./run.sh --trusted-profiles PATH --spacecraft NAME
```

Keep these options on one-shot commands as well. Adding `--dev` changes
the connection mode and keeps the same spacecraft.

### Sign in

The first time a command needs authentication, the client shows a web address
and a short code. Follow these steps when prompted during your first run:

1. Open the address in your browser and enter the code.
2. Sign in at `login.public.dphispace.com` with your email and password.
3. On your first sign-in, scan the QR code with your authenticator app, then
   enter the 6-digit code the app shows. The entry appears in your app as
   **DPhi Space**.
4. Return to the terminal. The client continues by itself once you've approved
   it in the browser.

Your session is saved on your computer (in the system keyring where
available, or in your local user state directory), so you can reuse it on later launches.

### Starting the client next time

The setup script launched the client for you this time. Next time, start it
from the repository folder with:

```bash
./run.sh
```

When you open the interactive CLI, it briefly checks the official repository.
If its `main` commit differs from your checkout, the CLI prints both commit
IDs. Press Enter to acknowledge the notice and continue signing in.

To update a clean `main` checkout whose `origin` is the official repository,
run these commands from your repository directory:

```bash
git pull --ff-only origin main
.venv/bin/python -m pip install -e .
```

If you have local changes, local commits, or a fork, review the changes on
[official main](https://github.com/DPhi-Space/omnisat-public/tree/main)
before integrating them.

To leave the client, type `quit` (or `exit`, or press Ctrl-D).

:::warning
Quitting discards commands that are still waiting in a queue. Wait until your
commands have finished before you quit.
:::

## Step 2: Find your way around the workspace

**What you're doing:** getting oriented before you send anything.

Setup opens the client's full-screen **workspace**. It has
three parts:

```text
┌─ Commands ──────┐┌─ Responses ──────────────────────────────────┐
│ dphi> _         ││                                              │
│                 ││                                              │
│ (you type here) ││ (results from the satellite appear here)     │
│                 ││                                              │
└─────────────────┘└──────────────────────────────────────────────┘
REAL                                           SIM 11-26 14:05 UTC
GEO ISL  ● | ≡ 0 | ▶ — commands
SBand ○ | ≡ 0 | ▶ — uplink
XBand ○ | ≡ 0 | ▶ — downlink
```

- **Commands (left).** You type at the `dphi>` prompt. The client confirms
  straight away that it has *queued* your command. It does not wait for the
  answer, so you can keep typing.
- **Responses (right).** Answers appear here when they come back from the
  satellite. Each one is labelled with the number of the command it belongs
  to.
- **Status footer (bottom).**
  - The first line shows your current mode (`REAL` here, in magenta; DEV is
    cyan) and the simulated spacecraft time (`SIM`). This is a once-a-minute
    sample. It can show a historical date or `SIM —` if no current sample is available.
  - **GEO ISL** is the real-time telecom link from the diagram above. Your
    commands travel over it. `●` green means connected, `○` red means not
    connected right now. `≡` shows how many commands are waiting, and `▶`
    shows which command is currently being sent.
  - **SBand** and **XBand** are the radio links for uploading and downloading
    files. Their symbols show predicted visibility. Use `telemetry links` for
    observed availability and `queue list` to check your own transfers.
    You won't need them on this page. If GEO ISL is down, a REAL command can wait for the link. Keep the client open and check the footer before resubmitting.

Useful keys:

| Key | What it does |
| --- | --- |
| **Tab** | Completes commands, and also IDs such as Run IDs, so you rarely need to copy them |
| **F1** or `help` | Opens the help overlay. Escape closes it |
| **F6** | Moves between the Commands and Responses panes, for scrolling |
| **Drag with the mouse** | Selects text. It is copied **when you release the button**, so there is no Ctrl+C |

:::note Copying on Linux and WSL
Copy-on-release needs a clipboard helper: `xclip` (X11) or `wl-clipboard`
(Wayland/WSLg). If copying fails, install one, or use **Tab** to fill in IDs
instead.
:::

Service commands are queued. Local commands like `help` run immediately.
It is not a normal shell, so commands like `ls` or `./run.sh` don't work at the
`dphi>` prompt.

## Step 3: Look at what you're about to send

**What you're doing:** reading the program before you send it, so you know what
to expect back.

In OmniCloud, you don't upload a program file directly. You describe the work
in a short YAML file called a **workload**. The workload says which software
package to start and what to run inside it. Open
`docs/examples/minimal-workload.yaml` in your editor:

```yaml
spec:
  components:
    - name: hello
      mode: job
      image: registry.dphi.space/base/pytorch:25.08-py3
      command: ["sh", "-c", "echo OmniCloud workload completed"]
```

Read it line by line:

- `components` lists the programs that run together. Here there is only one.
- `name: hello` is what this program is called in status and logs.
- `mode: job` means the program runs once and finishes. (A `service` would keep
  running until you stop it.)
- `image` is a **container image**: a packaged software environment that is
  already available on the satellite. This one contains Python and PyTorch.
- `command` is what runs inside it. Here, it just prints one line.

So the plan is simple: ask the satellite to start this container, let it print
`OmniCloud workload completed`, and then read that line back on the ground. If
you can do that, you can do the same with your own software later.

Each time you send a workload it becomes a **run**: one execution with its own
**Run ID**, which you use to follow it.

## Step 4: Run your first workload {#run-your-first-workload}

**What you're doing:** submitting the workload. This creates a run.

At the `dphi>` prompt, type:

```text
run create docs/examples/minimal-workload.yaml --idempotency-key first-run-001
```

An [idempotency key](guides/workloads.md#choose-idempotency-keys) identifies one
submission. If the connection drops and you’re unsure whether it arrived, repeat
the exact command with the same key within the retention window. A different
key requests another Run.

What happens next:

1. **On the left**, the client confirms immediately with something like
   `#1 create queued`. Your command is now waiting in the command queue. The
   footer shows `≡ 1`.
2. **In the footer**, `▶ #1` appears once the command is on its way over the
   telecom link.
3. **On the right**, once the link is available and the request completes, the satellite's answer
   arrives:

<RunAccepted />

The example values are made up. Yours will differ. The important part is the
**Run ID** (the long code after `Run`). `Pending` means that OmniCloud has
accepted your run but hasn't started the program yet. That's normal: being
accepted doesn't mean it's running yet. This
[acceptance receipt](concepts/glossary.md) records the phase at submission.

Lost the ID? On the same spacecraft and Tenant, try `run list` for active Runs
or `run history` for terminal Runs. See [Recover a Run ID](guides/workloads.md#recover-a-run-id).

## Step 5: Follow your run

**What you're doing:** asking the satellite how your program is getting on.

Type `run get `, then press **Tab**. The client suggests your Run ID, so you
don't need to copy it:

```text
run get YOUR_RUN_ID
```

Remember that each question travels to the satellite and back. **Expect a
response once the link is available and the request completes**. Watch the footer:
`≡` counts queued commands and `▶` identifies the active command. An active
command can still be waiting for the link.

A run normally moves through these phases:

```text
Pending  →  Running  →  Succeeded
(accepted)  (your program is executing)  (finished without errors)
```

Instead of asking repeatedly, you can let the client keep checking until the run
finishes:

```text
run wait YOUR_RUN_ID
```

<RunWait />

`run wait` only *watches*. If it gives up (after 5 minutes by default), your
run keeps going on the satellite. To stop a run, use `run cancel`.

## Step 6: Read what your program printed

**What you're doing:** fetching your program's output from the satellite.

```text
run logs YOUR_RUN_ID
```

You should see a single line with a timestamp, the component name (`hello`),
and the message your program printed:

```text
2026-11-05T10:00:00Z hello: OmniCloud workload completed
```

For longer output, logs are delivered in pages. You'll then also see a
`Next cursor: …` line, which you pass to `run logs --cursor` to get the next
page. This short program fits on one page, so that line doesn't appear.

## What just happened

You've completed the loop that every OmniCloud task follows, however complex:

```mermaid
flowchart LR
    A["Describe<br/>workload YAML"] --> B["Submit<br/>run create"]
    B --> C["Observe<br/>run get / run wait"]
    C --> D["Collect results<br/>run logs"]
```

**Diagram in words:** describe the work, submit it, observe it, and collect the
results.

1. **Describe:** you said *what* to run (a container image) and *how* (a
   command), in a workload file.
2. **Submit:** your request was queued on your laptop, sent over the simulated real-time
   telecom link, and accepted by OmniCloud on the satellite, which gave it a
   Run ID.
3. **Observe:** OmniCloud started the container. You checked its progress from
   the ground, with each check making the round trip.
4. **Collect:** you fetched what your program printed.

Real missions use exactly the same loop. The workload just runs your own image,
reads camera images or telemetry, and saves files that you then download over
the XBand link.

## Try DEV mode

**What you're doing:** seeing how much of the delay comes from the simulated
link.

Switch to DEV in the workspace:

```text
mode dev
```

On Linux you can also press Ctrl-Space. The prompt and borders turn cyan, and
the footer shows `DEV`. Now repeat a command:

```text
run logs YOUR_RUN_ID
```

It answers much faster, because DEV skips the wait for the real-time telecom
link. Switch back with `mode real`. To start the client directly in DEV next
time, run `./run.sh --dev`.

Use DEV to iterate quickly. Before you rely on a workflow, test it in REAL, so
the delays and link windows don't surprise you in orbit.

## Hand work to scripts and coding assistants
For reusable workload guidance in Claude Code, Codex, or OpenCode, see
[Install the OmniCloud CLI skill](guides/agent-skill.md).

So far you've worked interactively, which is the best way to learn. Once you
know what you want to do, you will often want a script, a CI job, or a coding assistant
to do it for you. For that, every workspace command also works as
a **single shell command**. It runs once, prints the result, and exits:

```bash
./run.sh run list
./run.sh --json run get YOUR_RUN_ID
```

- Run these in your normal terminal, not at the `dphi>` prompt.
- `--json` prints machine-readable output for programs to parse.
- The same link delays apply: in REAL mode, the command waits for the link
  before it returns.
- Sign in interactively once first. Scripts reuse your saved session.

The [`omnicloud-cli` reference](reference/omnicloud-cli.md) lists all commands,
exit codes, and scripting details.

## Where to go next

- **Run your own software:** [Workloads](guides/workloads.md) shows you how to
  create reusable workloads, and
  [image builds and storage](guides/image-builds-storage.md) shows you how to
  package your own code and save results.
- **Understand the platform:** [OmniSat and OmniCloud](concepts/platform.md),
  [Space environment and simulation](concepts/space-environment.md), and the
  [run lifecycle](concepts/workload-lifecycle.md).
- **See complete examples:** [Examples](examples/README.md), ranging from
  telemetry to imaging and LLM inference.
- **Something went wrong?** See [Troubleshooting](guides/troubleshooting.md) or
  write to [software@dphispace.com](mailto:software@dphispace.com).

To sign out, or to switch accounts, run `./run.sh logout`. To remove the
client, run `bash scripts/setup.sh --uninstall`. This deletes only the `.venv/`
folder in the repository.
