# `omnicloud-cli` reference

`omnicloud-cli` is the command-line client for customer-facing OmniCloud operations.
The CLI uses the public Ground endpoint. On the first authenticated command,
open the verification URL and enter the device code shown by the CLI. Use
`omnicloud-cli logout` to revoke the saved session and switch accounts.

```text
omnicloud-cli [--json] [COMMAND]
omnicloud-cli --dev workload list
omnicloud-cli logout
```

Omit `COMMAND` to enter the interactive queue workspace. Authentication uses Ground
independently of onboard connectivity; REAL operations wait for their required
communication channels. DEV mode also uses service and requires operator permission.

Use a complete one-shot command for automation. `--json` then writes the final
JSON result to stdout; wait progress is written to stderr.

The [wait-progress example](cli-output.md#wait-progress) shows the default
human-readable output and explains how to separate the two streams with `--json`.

Use `--spacecraft` with the spacecraft assigned during onboarding. The default
is Thor Stable. Your account needs access to the selected spacecraft, which
stays fixed for the CLI session.

If onboarding supplied an additional spacecraft profile, select it explicitly
for each session. Use only the trusted JSON file provided by your operator.

```sh
omnicloud-cli --trusted-profiles PATH --spacecraft SPACECRAFT
```

The file maps each additional spacecraft name to its approved HTTPS Ground
`endpoint` and a `dashboard_path` under `/grafana/` on that same host. A profile
cannot override a packaged destination or change the sign-in service. Ordinary
`--config` and `--endpoint` settings are limited to packaged destinations.
Missing or invalid selections stop the command before sign-in.

## Commands

| Resource | Alias | Actions |
| --- | --- | --- |
| `activity` | — | `list` (standalone CLI) |
| `workload` | `wl`, `w` | `list`, `get`, `create`, `update`, `start`, `delete` |
| `run` | `r` | `list`, `history`, `create`, `get`, `logs`, `exec`, `cancel`, `wait` |
| `build` | `b` | `create`, `list`, `history`, `get`, `logs`, `cancel`, `wait` |
| `image` | `i` | `list`, `import` |
| `storage` | `s` | `create`, `get`, `list`, `summary`, `delete`, `files`, `uplink`, `downlink` |
| `telemetry` | — | `orbit`, `stations`, `links` and `watch`. All accept `--json`. Orbit and links also accept `--watch`. |
| `billing` | `bl` | `control get`, `plan`, `usage`, `statement current`, `statement list`, `statement get`, `statement history` |

Run `help RESOURCE ACTION` in the interactive shell or this command without
authenticating:

```bash
omnicloud-cli RESOURCE ACTION --help
```

## Spacecraft dashboard

Run `omnicloud-cli dashboard` or type `dashboard` at the interactive prompt to
open the selected spacecraft’s Grafana dashboard in your default browser.
The shortcut follows the selected spacecraft in both DEV and REAL. Opening
the link starts a browser sign-in if needed. Viewing the dashboard requires both
spacecraft and dashboard access. If the browser cannot open, the CLI prints the link for
manual use and a one-shot invocation exits with status 1. This command has no
JSON result.

## Open the documentation

Run `omnicloud-cli docs` or type `docs` at the interactive prompt to open the
public OmniSat documentation in your default browser. The command works with
any spacecraft in either mode and uses no CLI sign-in. If the browser cannot
open, the CLI prints the link for manual use and a one-shot invocation exits
with status 1. This command has no JSON result.

## Orbital telemetry

`telemetry orbit` is a foreground read through GSM, outside the onboard queue.
It uses the default or explicitly configured GSM endpoint. Add `--watch` for updates until
Ctrl+C, or `--json` for a snapshot/JSON lines. It uses ground authentication and
remains available outside contact. See [orbital telemetry](../guides/telemetry.md#current-orbital-state-through-gsm)
for fields, reference frames, freshness and deployment requirements.

## Ground stations and link observations

`telemetry stations` lists the simulated stations in the selected run.
`telemetry links` reads GEO ISL, S-band uplink, and X-band downlink separately.
Both are foreground GSM reads and use the same ground sign-in as orbital
telemetry. `telemetry links --watch --json` emits one JSON object per line until
Ctrl+C. Stations support snapshots only. Use `telemetry watch --json` to stream
orbit and links as independently tagged JSON lines.
See [station and link telemetry](../guides/telemetry.md#ground-stations-and-link-observations-through-gsm)
for payload fields, run matching, and freshness.

## Accepting work

See the rendered [run acceptance](cli-output.md#run-acceptance) and
[build acceptance](cli-output.md#build-acceptance) examples for the IDs, phases,
and idempotency keys returned by submission commands.

An [acceptance receipt](../concepts/glossary.md) records the phase at submission.
Within the idempotency retention window, a same-key retry can return the original
ID and phase, including `Pending` after the work has finished. Use `run get`,
`build get` or `image import get` with the returned ID to read the current state.

These actions accept `--idempotency-key`:

- `image import` (submission only, with `VOLUME ARCHIVE REPOSITORY:TAG`)
- `workload create`
- `workload start`
- `run create`
- `build create`

`workload create` saves a definition and starts its first run. `workload update`
replaces the saved specification but does not start a run.

## Delete a saved Workload Definition

Use `workload delete NAME` in a one-shot terminal command to confirm deletion
at the prompt. Scripts and queued commands require `workload delete NAME --yes`.
The flag skips confirmation. Deletion does not accept `--idempotency-key`.
If the reply is lost, [check the definition before retrying](../guides/workloads.md#delete-a-saved-definition).

## Import an uplinked Docker image

Save one tagged image as an uncompressed Docker archive with `docker image save`.
Choose the platform your workload needs. The following example uses ARM64 for
Thor Stable and requires the ARM64 image to be present locally.

```bash
docker pull --platform linux/arm64 hello-world:latest
docker image save --platform linux/arm64 -o hello-world.tar hello-world:latest
./run.sh --spacecraft thor-devkit-stable --mode dev
```

Use `storage list` to choose a volume. Wait for the uplink to report success,
then pass the **same volume** and the volume-relative path to `image import`.
The volume is required, including when its name is `default`. Use a
Tenant-relative destination such as `examples/hello-world:v1` with an explicit
tag. OmniCloud adds the registry hostname and Tenant namespace.

```text
dphi> storage list
dphi> storage uplink default hello-world.tar hello-world.tar
dphi> storage files default
dphi> image import default hello-world.tar examples/hello-world:v1 --idempotency-key hello-import-v1
```

In REAL mode, wait for [S-band transfer and confirmation](#real-uploads) before
submitting the import. Press Tab to complete the volume, archive path, actions,
or a recently seen Import ID. The CLI learns suggestions from successful
commands. Run `storage list`, `storage files VOLUME`, or `image import list`
to populate them for your current account and endpoint.

Use the returned Import ID to follow progress. Within the idempotency retention
window, retry the same submission with the original key to recover its ID after
a lost reply. Use `image import list` to find recent imports and
`image import history` to find terminal imports.

```text
dphi> image import get YOUR_IMPORT_ID
dphi> image import wait YOUR_IMPORT_ID
dphi> image import logs YOUR_IMPORT_ID
dphi> image import history
```

Once the import succeeds, use the returned registry repository and digest as
`REGISTRY/TENANT/REPOSITORY@sha256:DIGEST` in your
[workload specification](../guides/workloads.md#use-an-imported-image).
This pins the image even if the tag is reused. Pull from a client that has
access to the registry for the selected spacecraft and credentials for the
Tenant repository.

If the source cannot be read, check the volume and path with `storage files`.
If archive validation fails, check the importer logs and recreate the tar from
one image with `docker image save`. A wait timeout only ends polling. To
request cancellation and check the final state, run:

```text
dphi> image import cancel YOUR_IMPORT_ID
dphi> image import get YOUR_IMPORT_ID
```

A completed publication can win the race with cancellation. Check the final
import state and registry digest before retrying under the same tag.

## Lists, history, and pagination

Compare [active runs](cli-output.md#active-runs),
[run history](cli-output.md#run-history), [active builds](cli-output.md#active-builds),
and [build history](cli-output.md#build-history). Examples include pagination
cursors, [empty lists](cli-output.md#empty-active-runs), and
[paginated logs](cli-output.md#program-logs).

`run list` and `build list` show active resources by default. `run history` and
`build history` show `Succeeded`, `Failed`, and `Canceled` resources by default.

Run and build list/history commands accept `--limit`, an opaque `--cursor`
returned as `nextCursor`, and repeatable `--phase` filters. Run and build log
commands accept their own `--limit` and `--cursor` options. Other list commands
have resource-specific limits; inspect their help rather than assuming the same
pagination contract.

`image list --repository` accepts a tenant-relative repository such as
`demo/hello`. Build responses return the fully qualified image reference, such
as `registry.dphi.space/tenant-a/demo/hello:v1`, for use in workload YAML.

## Follow Workload Run logs

```bash
omnicloud-cli run logs RUN-ID --component-name NAME --follow
omnicloud-cli --json run logs RUN-ID --component-name NAME --follow --limit 100
```

Start follow from a terminal as a standalone CLI invocation. Use a one-shot
`run logs` read with `--cursor` to browse older pages. Follow starts at the
latest retained page, waits five seconds between polls, and reads up to three
pages per poll to catch up. The follow default is 100 entries per page.
When the prior boundary cannot be recovered, the follower reports a gap and
continues with available output. The log API reads retained output, so late
entries older than the last observed timestamp may be missed.

Follow uses the configured spacecraft, mode, and public sign-in. In REAL mode,
reads continue to respect contact availability. The follower retries transient
read failures until contact returns, reports authentication and permission
errors, and ends after a final successful log read for a terminal Run. Use
Ctrl+C to stop at any time.

With `--json`, stdout is a stream of flushed JSON records, one per line.

| `type` | Fields |
| --- | --- |
| `log` | `timestamp`, `componentName`, and `line` |
| `gap` | `reason` is `continuity_unavailable` when bounded catch-up cannot establish continuity |
| `status` | `state` is `connected`, `reconnecting`, or `finished`. A finished record also has the terminal Run `phase`. |

## Storage volumes

```bash
omnicloud-cli storage create results 1Gi
omnicloud-cli storage get results
omnicloud-cli storage list --limit 10
omnicloud-cli storage list --limit 10 --cursor YOUR_NEXT_CURSOR
omnicloud-cli storage summary
omnicloud-cli storage delete results --yes
```

`create NAME SIZE` takes a storage quantity such as `1Gi`. Inspect
`summary` for the current minimum, maximum, and total requested-capacity limits.
Summary policy limits display `Unavailable` when the API omits them or returns
null. This does not mean unlimited storage; an entitlement or verified quota
limit may be unavailable.

Creation does not wait for provisioning. Use `get NAME` to observe `phase` and
`accessPhase`: even `Bound` can have file access `Pending`, `Failed`, or `Ready`.
`list` defaults to 10 volumes and accepts page sizes from 1 to 10. It returns
an opaque `nextCursor` when another page is available.

Human-readable output shows lifecycle and summary tables; global `--json`
preserves structured API fields for automation. `workload get NAME` shows each
component's mounts. Omitted mounts use implicit `default` at `/data`; an empty
list attaches no persistent storage. Explicit entries require `volume` and
`path` and attach exactly those volumes at their selected paths.

Output examples: [volume creation](cli-output.md#volume-creation),
[readiness](cli-output.md#volume-readiness), [listing](cli-output.md#volume-listing),
[capacity summary](cli-output.md#storage-capacity-summary), and
[workload mounts](cli-output.md#workload-mounts).

Explicit `default` is permitted. JSON output preserves the API response without
adding implicit mounts or derived paths.

`delete NAME` asks for interactive confirmation. Non-interactive deletion is
refused without `--yes`; that flag skips confirmation, not server protections.
Queued deletion also requires `--yes`; use a one-shot command for interactive
confirmation.
Deletion is asynchronous: acceptance is not completion. Only customer-owned
volumes can be deleted, not `default` or external volumes. Running workloads and
references in current Workload Definitions block deletion. Cancel runs and
remove those definition references before retrying; there is no force-delete.

See the [deletion acceptance message](cli-output.md#volume-deletion),
[file tree](cli-output.md#stored-files), [uplink result](cli-output.md#uplink-result),
and [downlink result](cli-output.md#downlink-result).

**Deletion permanently removes files. There are no platform backups or recovery,
and deletion can interrupt file transfers.** Keep an independent copy first.
Requested capacity is not a hard byte cap or actual file usage.
`activeRequested` and `activeVolumeCount` exclude terminating volumes;
`quotaUsed` includes their requested capacity until removal, with
`terminatingVolumeCount` reported separately.

Create/delete require human-only Storage management,
independent of Storage listing, uplink, and downlink permissions. Listing,
get, and summary require Storage listing. Workload machine identities cannot
manage volumes. There is no storage wait or resize command, or `cc-admin`
storage lifecycle command. See [Storage](../concepts/storage.md) and the
[named mount example](../examples/workloads/storage/README.md).

## Billing Manager

Billing reads use the signed-in Tenant from your token. The commands do not take
a Tenant ID:

```bash
omnicloud-cli billing control get
omnicloud-cli billing plan
omnicloud-cli billing usage
omnicloud-cli bl usage --compute --phase active
omnicloud-cli bl usage --storage --enrollment
omnicloud-cli billing statement current
omnicloud-cli billing statement list --limit 25
omnicloud-cli billing statement get STATEMENT-ID
omnicloud-cli billing statement history --statement-id STATEMENT-ID --limit 25
omnicloud-cli billing statement history --statement-id STATEMENT-ID --cursor NEXT-CURSOR
```

`bl plan` shows the effective capacity limits, including administrator increases.

See the [effective Plan output](cli-output.md#effective-plan) and
[enrollment output](cli-output.md#tenant-enrollment).
The `Concurrent Limit` column combines CPU cores, memory GiB, and GPU accesses
with their units; it is separate from included billing-period usage.
`--verbose` also shows the original enrolled meter terms. JSON retains the
original `meterTerms` and includes the active limits as `effectiveCapacity`.

The [verbose Plan example](cli-output.md#enrolled-versus-effective-limits)
shows original enrolled terms alongside the effective limits.

`usage` shows period-to-date monthly usage, resource overage, and provisioned
storage usage by default.

The [default usage example](cli-output.md#monthly-usage-and-overage) shows all
three summary tables. [JSON output](cli-output.md#exact-json-quantities) keeps
the full underlying quantities and reservations.

Every billing command accepts `-v` / `--verbose`; the `Details` metadata box
appears only when requested. Statement pagination cursors remain visible without
verbose output, and Statement resource quantities appear as a compact summary.

Compare the [verbose Details excerpt](cli-output.md#verbose-evidence-metadata),
[Statement list](cli-output.md#closed-statement-list), and
[current Statement](cli-output.md#current-statement).

`bl control get` shows each resource as **Allowed** or **Blocked**, with its
reason, remaining allowance, and decision validity. Reservation uncertainty and
expired control snapshots are displayed separately. Use `--verbose` for decision
codes and timestamps, or `--json` for exact decimal quantities. See
[Resource Overage](../billing/usage.md#resource-overage) for allowance rules.

Output examples: [Allowed and Blocked resources](cli-output.md#admission-control)
and [an expired snapshot](cli-output.md#expired-admission-snapshot).

The [verbose control example](cli-output.md#verbose-admission-details) includes
decision codes and the validity timestamp.

Use `--storage` to show only the storage reservation table, even with `--verbose`.
Use `--compute` to add compute reservations, and repeat
`--phase active|released|release_missing` to filter displayed reservations. A
phase filter by itself shows matching compute reservations. `--verbose` restores
all usage metadata and both reservation tables unless `--storage` is selected;
`--enrollment` also displays the current Tenant enrollment before usage unless
`--storage` is selected.

Compare [compute reservations](cli-output.md#compute-reservations),
[storage reservations](cli-output.md#storage-reservations), and the
[filtered uncertain reservation](cli-output.md#uncertain-reservation-evidence).

`statement current` adds resource quantities, operation attribution,
and completeness information. `statement list` and `statement get` read immutable
closed history; list accepts `--cursor` from the previous page. Use `--json` for
automation; resource quantities retain their exact decimal strings.
For `usage`, JSON always contains the full raw usage response, regardless of
display flags. With `--enrollment`, it is wrapped as `usage` plus `enrollment`.
The same commands and `bl` shorthand work in the interactive shell.

See [closed revision details](cli-output.md#closed-statement-detail) and
[paginated rating history](cli-output.md#rating-revision-history) for those results.

See [Understand billing usage](../billing/usage.md) for the meaning of included
usage, remaining allowance, actual resource overage, and each displayed
meter unit.

The Billing Manager client uses the public gateway at
`https://api.dphi.space/billing-manager` by default. Set `BILLING_MANAGER_URL`
only for an approved development endpoint. Billing reads require Billing Reader
access; Control Status requires the corresponding Usage Control permission. The
CLI derives Tenant identity from the signed-in token and never accepts a Tenant
override for these reads.

## Inspect local operation history

```bash
omnicloud-cli activity list
omnicloud-cli --json activity list
omnicloud-cli activity list --all-spacecraft
omnicloud-cli --no-activity --json run list
```

Activity lists customer service operations started by this OS user, including
interactive queue submissions and one-shot commands. It reads local state without
signing in or connecting to GSM. The default view includes both DEV and REAL for
the selected spacecraft. Use `--all-spacecraft` for the other spacecraft recorded
on this workstation. Pass `--no-activity` before an automated command to omit it
from history.

JSON output has a `version` of 1 and an `operations` array. Each entry contains a
stable local `id`, an `operation` name, `spacecraft`, `mode` (`dev` or `real`),
`source` (`interactive` or `one_shot`), and a `state` (`pending`,
`waiting_for_contact`, `active`, `completed`, `failed`, `canceled`, or `unknown`).
The four UTC timestamps are `submitted_at`, `started_at`, `finished_at`, and
`updated_at`. A timestamp that has not occurred is null. `run_id` is null unless
the command returned one. Use `run get` for the current phase of that Run. The
operation outcome reports what happened to the local command.

If a CLI process disappears, its last recorded state stays visible and
`session_ended` becomes true after its local heartbeat expires. History keeps
live operations and up to 200 other summaries updated in the last 24 hours.
Older entries are hidden immediately and pruned on the next write. The store
does not save command arguments, credentials, output, or logs. Writes are
best-effort, so a crash or unavailable state directory can leave a summary
missing or incomplete without affecting the original operation.

## Concurrent operation queues

Commands, storage uplinks, and storage downlinks each have a DEV and a REAL
FIFO queue: six independent queues, each running one operation at a time. Mode is captured at submission;
changing mode affects subsequent submissions only.

For independent work, submit these without waiting between lines:

```text
storage downlink results report.csv ./report.csv
storage uplink inputs ./input.csv input.csv
storage list
```

Dependencies are manual: wait for the upload's successful completion before
submitting work that reads `input.csv`. Link availability still controls actual
progress. Conflicting file paths are not detected automatically.

Use `queue list|pause|resume|clear [commands|uplink|downlink]`; omitting the target
selects all three queues in the selected mode. Add `--mode dev|real|all` to
target a different mode. List defaults to both
modes. Pause stops new dispatch, and clear cancels pending work.
`queue cancel ID` cancels pending work or requests a stop when safe. An unknown
outcome pauses its queue; inspect remote state before resuming. Resume does not
replay the uncertain operation.

## Interactive terminal

`run exec` is unavailable through the standard customer connection in both
REAL and DEV. The following syntax applies only to users with a separate
developer connection and terminal access.

```bash
omnicloud-cli run exec RUN-ID
omnicloud-cli run exec RUN-ID --component NAME -- /bin/bash
```

`--component` is required when the Run has more than one component. The command
after `--` defaults to `/bin/sh`. Your Tenant must have been granted terminal
access.

Run it directly from a terminal: it is not available in the interactive shell,
requires a terminal on stdin and stdout, and is not supported on Windows (use
WSL). `omnicloud-cli` exits with the remote command's exit status. If the session ends
for another reason, such as the maximum session duration, it prints the reason
and a session ID for support, and exits `1`.

See the [legacy terminal-close example](cli-output.md#legacy-terminal-close-messages)
for that message format; it does not imply availability through the service.

## Wait behavior

The [wait-result example](cli-output.md#wait-result) shows a successful terminal
observation. [Failed component output](cli-output.md#failed-component-diagnostics)
shows why the returned phase matters independently of an HTTP request's success.

`run wait` and `build wait` poll every 5 seconds for at most 300 seconds by
default. Change these with `--interval` and `--timeout`.

A wait observes only. A timeout, Ctrl-C, or closed terminal does not cancel the
remote resource. Use `run cancel` or `build cancel` separately.

A `run cancel` reply can still show `Pending` or can show `Canceling`. Use
`run wait` to observe a terminal state. `Canceled` confirms cancellation.

In the direct interactive shell, Ctrl-C stops the running command and returns to the
`dphi>` prompt. A command that changes state, such as `run create`, may
already have taken effect. At the prompt, Ctrl-C discards the current line; use
`quit`, `exit`, or Ctrl-D to leave the shell.

## Exit status

The [request-error example](cli-output.md#request-errors-and-correlation-ids)
shows the HTTP status and correlation ID to retain alongside the exit status.

| Status | Meaning in one-shot mode |
| --- | --- |
| `0` | Command completed, or a wait reached `Succeeded`. |
| `1` | Request/authentication failure, wait timeout, or a wait reached `Failed` or `Canceled`. |
| `2` | Invalid command-line syntax or option value. |
| `130` | Interrupted with Ctrl-C. |

Getting a resource whose phase is `Failed` still exits `0` when the HTTP request
itself succeeds. Use the returned phase when writing automation.

## Credentials and local state

The CLI signs in through public Keycloak. On first use, open the verification
URL shown on stderr and approve the device code. The CLI saves the offline
refresh token in the system keyring when available. Otherwise it stores the
token in a mode-0600 file under `$XDG_STATE_HOME/omnicloud` (default
`~/.local/state/omnicloud`). Later invocations refresh the saved session.
Run `omnicloud-cli logout` to revoke it and remove the local copy.

Observed Run and Build IDs are stored for completion in
`${XDG_CACHE_HOME}/omnicloud-cli/ids.json`, or
`~/.cache/omnicloud-cli/ids.json` when `XDG_CACHE_HOME` is unset.

## Command shorthands

Full names and aliases can be mixed in interactive and noninteractive commands.
Resource aliases are `w` / `wl` (workload), `r` (run),
`b` (build), `i` (image), `s` (storage), and `bl` (billing).

Actions use their first letter: `l` list, `g` get, `c` create,
`u` update or uplink, `s` start, `h` history, `e` exec,
`w` wait, `f` files, and `d` downlink.
Use `lo` for logs and `ca` for cancel.

Billing aliases are `c` control, `p` plan, `u` usage, and `s`
statement. Statement `c` means current. For example:

```text
dphi> wl c cuda docs/examples/gpu/cuda-multi.yaml
dphi> r l
dphi> r lo RUN-ID
dphi> bl p
dphi> bl u --storage
dphi> bl s c
```

Interactive builtins also accept `h` (help), `c` (clear), and `q`
(quit). Tab completion and contextual help recognize aliases.

### Connection settings

The CLI sends authentication requests to `https://login.public.dphispace.com`
and command requests to `https://ground.public.dphispace.com`. Realistic mode
is the default and waits for fresh GEO ISL connectivity. Use `--dev` when the
operator has enabled DEV.

Set default mode, error policy, and timeouts in
`$XDG_CONFIG_HOME/omnisat/config.json` (default
`~/.config/omnisat/config.json`). Command-line flags override those defaults.
The error policy controls the interactive queue, and the connection timeout
bounds pre-dispatch waiting. Interactive exec over WebSocket is unavailable
through GSM.

Interactive gateway sessions show a live GEO ISL status below the prompt.
The status reflects observed connectivity: connected, disconnected, unknown, or
status unavailable. In dev mode, direct access remains available independently of
the observed communication status. The CLI shows S-band and X-band visibility forecasts where available.
There is no GEO ISL forecast.

### Status symbols and mode colors

See the [rendered queue/footer](cli-output.md#queue-and-footer) and
[transfer-progress snapshots](cli-output.md#transfer-progress) for actual text
with colors removed.

DEV is bright cyan and REAL is bright magenta. The `dphi>` prompt uses the same
mode color. Connection colors are independent of mode: dev access can execute
while GEO ISL is disconnected, unknown, or unavailable.

```text
REAL                                         SIM 05-27 12:12 UTC
GEO ISL  ● | ≡ 2 | ▶ #4 commands
SBand ○ | ≡ 0 | ▶ — uplink
XBand ○ | ≡ 0 | ▶ — downlink
```

| Indicator | Meaning |
| --- | --- |
| Green `●` | GEO ISL is confirmed connected. |
| Red `○` | GEO ISL is confirmed disconnected. |
| Amber `◌` | Telemetry cannot establish GEO ISL connectivity. |
| Amber `◌` | The status endpoint is unreachable or returned invalid data. |
| `≡ N` | Pending command count, including zero. |
| `▶ #ID` / `▶ —` | Active command ID / idle. |
| Header `REAL` / `DEV` | Selected mode for subsequent submissions. |
| `⏸ REASON` | Queue pause reason; omitted while the queue is not paused. |

The interactive `help` command includes this legend. Text and symbols remain
readable without color; `NO_COLOR=1` disables color. Direct sessions without a
gateway use a neutral prompt. Startup status messages go to stderr, preserving
one-shot JSON stdout.

### Saved launch

Run `./run.sh` to start the CLI installed by setup. The launcher resolves the
installation relative to its own path and forwards CLI arguments. New
interactive sessions start in REAL unless a launch option selects DEV.

The CLI can reuse the session you approved in your browser. It saves the
refresh token in the system keyring when available and in its user state
directory otherwise. Use `./run.sh logout` to revoke the saved session or switch
accounts.

### Interactive workspace

Queued gateway sessions in both DEV and REAL use independent command/input
and response panes in a fixed vertical split: commands occupy the left quarter,
and responses the remaining three quarters. Only `--layout right` (also the
JSON `layout` default) is supported. Unsuitable terminals retain a line-oriented
fallback; direct sessions and one-shot/JSON commands keep their existing presentation.

`mode` displays the selected mode. `mode real` and
`mode dev` set it in both full-screen and inline sessions. Use these portable
commands on macOS as well. Ctrl-Space is an optional Linux convenience using
the same mode setter. Mode changes update the prompt, borders and status for
subsequent submissions; they are not persisted for the next launch. Typed input and pending operations
are preserved. Each operation captures its mode at submission and retains it while
pending, active, or awaiting a safe retry. The four-line footer shows the selected mode and SIM time on its first line,
then the selected mode’s command, uplink and downlink queues in aligned columns.
The header counts active, pending, and paused queues/work in the other mode
(compact `bg A/P/S` on narrower terminals). Captured
operation modes remain available in `queue list`; switching modes adds no
per-queue mode badges. Switching remains available during credential entry.
DEV still requires operator permission. `layout right` retains the fixed split.
F6 switches between input and responses; Escape returns to input. Page Up/Down,
Ctrl-Home/End, and the mouse wheel navigate responses. Panes and Help use thin,
bold borders and titles in electric cyan (`#00E5FF`) for DEV or vivid magenta
(`#FF4FD8`) for REAL, with terminal color-depth fallback. Command and response contents
remain neutral. Help highlights headings in the mode color, command names in
cyan, shortcuts in amber, and aliases in dim text. Only the compact status row
stays at the bottom. New output follows only while at the bottom; returning to
the bottom resumes following.

The prompt starts at the top of the command pane and moves down as commands,
acceptance messages, and local output accumulate. Once full, the transcript
scrolls upward while input stays visible. Usage errors and local validation,
queue listings, layout feedback, and credential controls appear beside input.
Queued execution results, progress, remote errors, and authentication failures
appear in responses, labeled by command ID. Text and tables reflow to the
response width. Responses remain until session exit.

`help`, `h`, Ctrl+/, and F1 open a centered help overlay grouped into Commands,
Queue, Layout and shortcuts, and Status. Each command appears once with its
aliases and description. Contextual help such as `help storage` uses the same
panel and retains usage, arguments, options, and defaults. `j`/`k` scroll help
down/up, alongside arrow keys, Page Up/Down, and Home/End. Escape closes help,
and Ctrl+/ or F1 toggle it. Closing
restores prior focus, input, and transcript scroll positions. Background work
continues while help is open.
See the [rendered storage help](cli-output.md#command-help) for a text example.

Inline mode prints the same styled help content without an overlay. `NO_COLOR`
disables help colors without changing its structure. Scrollbars are
hidden; keyboard and mouse scrolling remain available.

Completion suggestions appear while typing or on Tab, inside the command pane.
Arrow keys select suggestions; Escape dismisses the popup without submitting.
Aliases share one suggestion, such as `storage (s)` or `workload (wl, w)`.
Matching an alias and selecting the suggestion inserts the canonical command;
manually entered aliases remain valid. Inline prompts use the same grouping.
`clear` (or `c`) and Ctrl+L clear only the command transcript, returning its
prompt to the top. Ctrl+L preserves typed input and history. Response contents
and scroll position, queue records, and execution are preserved. Inline mode
retains normal terminal clearing. `queue clear` still cancels pending work.
Below 60 columns or 12 rows, the shell retains responses and shows input, status,
and a resize notice.

`login` uses a masked credential prompt excluded from transcripts and
history. Ctrl-C clears command input while background work continues. Quit/EOF
restores the terminal before any warning about interrupted remote work is printed.


Drag to select text within Commands or Responses and release to copy plain
text, including displayed line breaks and table content. Selection is clamped to
the starting pane and excludes outer pane borders and the footer.
Only that pane's content freezes during the drag: new output is collected and
reconciled on release, while operations and the footer keep updating. The wheel
scrolls the selected pane; holding a drag at an edge scrolls at a bounded rate.
Escape or resize cancels without copying. A click alone does not copy. Brief
footer feedback reports copy success or an actionable failure.

Clipboard transport uses `pbcopy` on macOS, `wl-copy` on Wayland, and `xclip`
on X11, sending text through stdin. On Ubuntu, Debian, and WSLg, setup offers to install a missing helper. On Arch,
setup reports which package to install. A desktop clipboard service is needed;
selection remains usable in unsupported/headless environments. This pane-managed
selection replaces native terminal dragging in the full-screen workspace; inline
sessions retain the terminal's selection behavior.

### Queue execution

Compare [pending commands and their footer](cli-output.md#queue-and-footer),
[authentication correction](cli-output.md#authentication-correction), and
[a DEV mode refusal](cli-output.md#dev-mode-refusal). The examples are generated
by the actual queue handler using fictional local state.

One-shot gateway commands capture credentials and authenticate through Ground at
startup, then wait for communication before executing onboard requests. DEV mode
skips that connectivity wait.

Interactive gateway shells authenticate through Ground before opening the
workspace, independently of onboard connectivity. Initial authentication does
not require `login` or `queue resume`. Operations are validated and accepted
into six session-local FIFO queues: commands, uplink, and downlink in each mode.
Each operation receives a unique numeric ID and returns immediately to the prompt.
One operation per queue can execute, up to six simultaneously. Waiting for
connectivity or completion blocks only its mode queue. DEV operations can start
even while REAL operations of the same type are active and waiting.
Each operation uses its submission-time mode; DEV bypasses the connectivity wait.
Three compact rows show the selected mode’s active IDs, progress or waits, pending counts, and
pause reasons. Commands appear on the GEO ISL row, uplinks on the SBand row, and
downlinks on the XBand row alongside their predicted windows. Band indicators
describe predicted visibility, not guaranteed radio capacity. The simulation clock
remains shared.
Use `queue cancel ID` for dispatch-safety checks and refusal explanations.

| Local control | Effect |
| --- | --- |
| `queue list [TARGET]` | Inspect operation history in submission order. |
| `queue pause [TARGET]` | Prevent new dispatch; let active operations finish. |
| `queue resume [TARGET]` | Acknowledge pauses without replaying uncertain operations. |
| `queue cancel ID` | Cancel pending work, stop local waiting or request cancellation of a waiting transfer. |
| `queue clear [TARGET]` | Cancel pending operations; leave active operations alone. |
| `login` | Reset the failed sign-in, then use `queue resume` to continue with device approval. |
| `help`, `clear`, `quit` | Remain available while disconnected or executing. |

`TARGET` is `commands`, `uplink`, or `downlink`; omitting it selects all three
queues in the selected mode for pause, resume, and clear. These commands and list
accept `--mode dev|real|all` for mode selection. List defaults to both
modes, retains submission order, and includes captured mode and queue type.
Cancel uses a session-wide operation ID regardless of the selected mode.

For example, submit a REAL uplink and command, then press Ctrl-Space to select
DEV and submit a command and downlink. The DEV work starts without waiting for
the REAL work. `queue list` shows both; `queue pause uplink` pauses only DEV
uplinks, and `queue resume commands --mode real` resumes REAL commands.

DEV and REAL access the same tenant resources. Wait for an operation to finish
before submitting dependent work, even across modes. No file-conflict detection
or automatic cross-queue dependencies are provided.
`login` is global and requires all active operations to finish or be safely
canceled first. It preserves queued work and existing pause reasons. Corrected
credentials do not resume dispatch; explicitly resume the desired mode, or use
`queue resume --mode all`.

At startup the CLI refreshes a saved session or waits for device approval
before opening the shell. Authentication failures block new dispatch in both
modes while active operations settle. Running `login` preserves existing
unknown-outcome pauses. A failed initial login leaves its service command
pending. A refresh failure during an active service command fails that
command. Resuming the queue dispatches pending work.

If the service refuses DEV mode, the CLI reports that mode is disabled and
pauses that queue without discarding credentials. To use REAL, cancel the
pending DEV operation and submit it again after switching mode. Alternatively,
have the operator enable DEV and use `queue resume`. A mode
refusal after earlier requests completed leaves an unknown outcome; inspect
that outcome before retrying. Normal sign-in and tenant permissions still apply.

YAML workload/build inputs are captured in memory at
submission. Editing or deleting the source later cannot change queued work. Streams,
devices, directories as uplink sources, and interactive `run exec` are rejected.
Downlink destinations are checked locally at submission and again at execution.
Commands do not substitute values or resolve dependencies from earlier results.

`--error-policy fail|continue` (or JSON `error_policy`) defaults to `continue`.
`fail` records an ordinary failure and pauses its queue; `continue` records it and
proceeds within that queue. Unknown outcomes, including partial operations whose
later requests cannot dispatch, always pause their queue and are never replayed automatically.
`queue resume` permits subsequent commands; retrying a failed or uncertain command
requires a new submission. Only the existing narrow per-request retry after an
explicit pre-dispatch refusal is allowed.

`queue cancel ID` stops local authentication or connectivity waiting, records one
cancellation, and advances to the next command unless paused. It does not undo
any token issuance. Once a command has started an onboard service request,
the CLI refuses cancellation even while waiting for a reply.

A waiting REAL station transfer can already have triggered onboard preparation.
The CLI requests cancellation from Ground and keeps the operation active while
it waits for the reply. If Ground confirms cancellation before onboard preparation,
the operation becomes `canceled`. If Ground cannot confirm cancellation or onboard
work may have started, the operation becomes `unknown` and its queue pauses.
Check the outcome before using `queue resume`. Once the CLI starts sending the
upload or receiving the download, it refuses local cancellation.

Ctrl-C clears prompt input without canceling background execution; use queue
controls to manage work. Quit/EOF discards pending commands and closes
clients and tasks. Interrupted active work is reported as potentially having taken
effect remotely. Records and configuration snapshots exist only for this CLI session and
are discarded on exit. Results and errors include their command IDs.

Connection waiting is unlimited by default. Set JSON `connection_timeout` to
`null` for unlimited or to positive seconds, or use `--connection-timeout SECONDS`.
One-shot initial login gets its own budget. Each queued command gets a fresh budget
shared by its initial authentication or token refresh and all its requests. Idle
queue and prompt time consume none of it.
Connection waiting is separate from HTTP I/O timeouts. `--request-timeout SECONDS` or JSON
`request_timeout` controls the gateway HTTP timeout floor (default 120 seconds),
retaining longer operation-specific values. Progress goes to stderr.

For ordinary REAL requests, Ground allows up to 40 seconds overall, including
up to 15 seconds for authorization. An individual upstream I/O operation
can time out after 10 seconds without progress. Raising the CLI timeout
does not extend these limits. File transfers have a separate lifecycle.

For one-shot execution, a timeout before dispatch reports `Command not sent` and exits nonzero.
`Outcome unknown` means execution may have occurred but the response may have
been lost; the CLI exits nonzero and does not replay it. Definite authorization
and backend errors retain their original meaning. A definite 401 can refresh the
token once and repeat the rejected request. Compound commands can partially
complete; a later unsent request does not erase earlier execution.

Commands run sequentially with current authentication at dispatch. Streamed
uplinks refused by a gate race are reported unsent rather than replaying a
consumed input stream.

During interactive file transfers, the footer shows orange `↑UL` uplink progress
or blue `↓DL` downlink progress on the right. Known sizes show a percentage and
transferred/total bytes; waiting or unknown sizes use an animated bar. Uplink
counts bytes handed toward service and stays at `confirming` until the service
acknowledges success. Downlink finishes after the destination file is replaced.
The footer shortens on narrow terminals, and progress disappears when the
command ends. Outcomes remain in command results; progress adds no transcript
entries. `NO_COLOR` disables transfer colors.

The workspace opens directly at `dphi>` without a startup banner. Acceptance is
shown as `#2 create queued` beside input; the response has one `#2 create response`
heading without a completion banner. Escape closes Help without another key.
The response wheel scrolls one line at a time; Page Up/Down and Home/End are
available when the response pane has focus. Full response history is retained
for the session. Reading older output stops following new output; returning to
the bottom resumes following. Appending output formats only new entries, and
scrolling or status updates do not reformat results. Resizing reformats for the
new width and preserves the viewed response block where possible.

### REAL uploads

**Station profile (v2)**

[Update the CLI before switching profiles](../guides/image-builds-storage.md#real-file-transfers).
Keep the source file unchanged and the CLI open. Ground coordinates the request
over GEO ISL, then stages your file at the station when it reaches the front
of the queue. S-band can continue during a GEO outage and resume at the same
station on another pass. The default limit is 500,000,000 bytes.
`waiting_idrs` means preparation needs GEO ISL. `waiting_equipment` means
the equipment is busy or unavailable. The initial upload percentage measures
staging at the station. The later `S` percentage measures radio progress.
`waiting_s` means waiting for usable S-band contact and `confirming` can
include waiting for GEO ISL to return.

Wait for confirmed import before starting a job that uses the file. A full
radio transfer can still be waiting for GEO, destination validation or a write.
If import fails, correct the problem and submit again. If the outcome is unknown,
inspect the destination first. See [REAL file transfers](../guides/image-builds-storage.md#real-file-transfers)
for commands and cancellation behaviour.

**Earlier pilot profile**

`storage uplink` waits in a shared S-band FIFO before sending the file. The initial
total file limit is **500 MB (500,000,000 bytes)**; your environment may configure
a different limit. It is a total-file limit, not a per-pass limit: a file can
retain progress across several passes. Rates follow the simulated radio state.
Only the request at the front of the queue earns usable capacity.

The footer distinguishes queue position, waiting for S-band, **simulated** bytes
and percentage, authentication, actual HTTP sending, and confirmation. Simulated
100% means the upload is eligible to send; it does not mean the destination has
received the file. Predicted visibility is informational, not a completion ETA.

Keep the source file present and unchanged from queue submission through completion.
Uploads are streamed from the source rather than copied into a local snapshot.
This also applies to queued DEV uploads; DEV keeps its direct upload behavior.
No automatic source-version check is performed.

Progress belongs to this CLI session. Keep it open; normal exit attempts to cancel
waiting uploads. An interrupted connection expires after 60 seconds without a
keep-alive by default. Service restart loses tickets; simulation restart fails
waiting uploads. Explicitly resubmit to restart simulated progress.

Once the ticket is ready, GSM authorizes the upload and streams the file to
the onboard gateway over its direct service path. GEO ISL (reported as GEO ISL
in the CLI) may be offline. REAL commands still wait for that relay.
A failed final upload requires an explicit retry with a new simulated wait.
If the outcome is uncertain, inspect the destination before retrying.
Cancellation is refused once the final upload starts.

### REAL downloads

**Station profile (v2)**

Ground requests the file over GEO ISL. The onboard service checks access and
stages the file or directory archive on the spacecraft. The default limit is
1,000,000,000 bytes including archive overhead. Once prepared, the transfer can
finish with GEO offline. A station must receive one complete X-band transmission.
During `waiting_x`, Ground is waiting for a complete receipt. If the attempt
has no receipt, confirmation can wait for GEO. After an explicit missed-receipt
error, submit a new request from byte zero. `fetching` tracks bytes moving to
Ground after reception. The CLI checks the size and checksum before replacing
your local file. Cleanup can wait until GEO returns.

**Earlier pilot profile**

`storage downlink PVC PATH LOCAL-PATH` first fetches the file into a temporary,
private ground cache, then waits in the shared X-band FIFO before receiving it.
GSM can authorize and stage the file while GEO ISL and X-band are offline.
Directories use Downlink Service's existing tar archive behavior. The total
limit is **1,000,000,000 bytes**, including a generated archive. No listing is
needed to start a download. DEV keeps its existing direct behavior.

The footer shows fetching, FIFO position, waiting for X-band, simulated progress,
actual receiving, saving, and completion. Fetching earns no radio capacity; a
fetching request at the front blocks later downloads. S-band uploads continue
independently. A file can retain simulated progress across several passes.
Simulated 100% means ready for delivery. Completion appears only after the full
file has been saved and the destination replaced atomically.

Staging fixes the downloaded copy: later onboard changes do not affect it.
Changes during fetching remain your responsibility. Ground does not lock the
source or check its version. Fetches time out after five minutes by default.
Ground reserves the full 1 GB limit before accepting each request, with a 4 GB
global budget and 2 GB per tenant; busy caches reject admission until space is
released. Completed fetches retain only their actual size against those budgets.

Keep the CLI open. It sends heartbeats every five seconds while fetching,
waiting, authenticating, and receiving; the default lease is sixty seconds.
Normal exit attempts cancellation. Ground restart loses tickets and removes
orphaned cache files; simulation reset fails outstanding transfers. Cancellation,
expiry, and failure remove the cached copy. Cancellation is available until
delivery begins. Delivery is a single attempt, with no range or resume support.
An interrupted delivery requires an explicit new request, fetch, and simulated
wait; it leaves an existing local destination intact and removes local partials.

A receipt permits status, keep-alive, and cancellation only. Receiving bytes
also requires a valid customer token matching the original tenant and subject.
A valid token can retrieve a ready cached copy without GEO ISL contact. Login and
refresh still use the normal REAL GEO ISL path. Cached delivery makes no
further onboard request and does not occupy the simulated radio FIFO.

### Ground login and forecasts

With a GSM endpoint, the CLI validates credentials and tenant through ground
login before opening the workspace. A rejected login exits without opening it.
The in-memory session is reused for commands, refresh and orbital reads.
REAL service requests still wait for GEO ISL contact; login and pass forecasts do
not. On the v2 station profile, Ground estimates station visibility from a current
read-only spacecraft observation and the station catalogue. A forecast does
not reserve pointing or confirm a usable link. Earlier pilot deployments use
the onboard Orbit Service through the direct gateway for forecasts.
The footer uses fixed-width `REAL` and `DEV` labels.

The right side of the footer shows `SIM MM-DD HH:MM UTC`, sampled at login
and once per minute from ground orbital telemetry. It does not tick locally.
`SIM —` means no current sample is available; the clock yields to command status
and transfer progress when the terminal is too narrow.

## Upgrade mode settings and link checks {#upgrade-mode-settings-and-relay-telemetry-queries}

Upgrade the CLI when your operator switches GSM to the new mode contract. In
existing CLI configuration files, change the old mode value `realistic` to
`real`. Use `--mode real` in scripts and `mode real` in the interactive CLI.

For the geostationary relay, use `telemetry links --json` and check
`links.geo_isl.freshness` before reading `links.geo_isl.available`. A null
value means there is no current evidence. Workload telemetry does not expose
the spacecraft’s internal relay state.
