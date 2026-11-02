# `cc-cli` reference

`cc-cli` is the command-line client for customer-facing OmniCloud operations.
It requires a username and Tenant ID:

```text
cc-cli USERNAME TENANT [--json] [--insecure] [COMMAND]
```

Omit `COMMAND` to enter the interactive shell. The shell authenticates once,
uses human-readable output, remembers observed Run and Build IDs for tab
completion, and remains open after a command error.

Use a complete one-shot command for automation. `--json` then writes the final
JSON result to stdout; wait progress is written to stderr.

`--insecure` disables certificate verification. It is unsafe for normal pilot
use and should be reserved for intentional local development.

## Commands

| Resource | Alias | Actions |
| --- | --- | --- |
| `workload` | `wl` | `list`, `get`, `create`, `update`, `start` |
| `run` | `r` | `list`, `history`, `create`, `get`, `logs`, `exec`, `cancel`, `wait` |
| `build` | `b` | `create`, `list`, `history`, `get`, `logs`, `cancel`, `wait` |
| `image` | `i` | `list` |
| `storage` | `s` | `create`, `get`, `list`, `summary`, `delete`, `files`, `uplink`, `downlink` |
| `ai` | None | `models`, `chat` |
| `billing` | `bl` | `control get`, `plan`, `usage`, `statement current`, `statement list`, `statement get`, `statement history` |

Run `help RESOURCE ACTION` in the interactive shell or this command without
authenticating:

```bash
cc-cli USERNAME TENANT RESOURCE ACTION --help
```

## Accepting work

These actions accept `--idempotency-key`:

- `workload create`
- `workload start`
- `run create`
- `build create`

`workload create` saves a definition and starts its first run. `workload update`
replaces the saved specification but does not start a run.

## Lists, history, and pagination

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

## Storage volumes

```bash
cc-cli USERNAME TENANT storage create results 1Gi
cc-cli USERNAME TENANT storage get results
cc-cli USERNAME TENANT storage list --limit 10
cc-cli USERNAME TENANT storage list --limit 10 --cursor YOUR_NEXT_CURSOR
cc-cli USERNAME TENANT storage summary
cc-cli USERNAME TENANT storage delete results --yes
```

`create NAME SIZE` takes a Kubernetes storage quantity such as `1Gi`. Inspect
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
Explicit `default` is permitted. JSON output preserves the API response without
adding implicit mounts or derived paths.

`delete NAME` asks for interactive confirmation. Non-interactive deletion is
refused without `--yes`; that flag skips confirmation, not server protections.
Deletion is asynchronous: acceptance is not completion. Only customer-owned
volumes can be deleted, not `default` or external volumes. Active Pods and
references in current Workload Definitions block deletion. Cancel runs and
remove those definition references before retrying; there is no force-delete.

**Deletion permanently removes files. There are no platform backups or recovery,
and deletion can interrupt file transfers.** Keep an independent copy first.
NFS requested capacity is not a hard byte cap or actual file usage.
`activeRequested` and `activeVolumeCount` exclude terminating volumes;
`quotaUsed` includes their requested capacity until removal, with
`terminatingVolumeCount` reported separately.

Create/delete require human-only Storage management (`storage.manage`),
independent of Storage listing, upload, and download permissions. Listing,
get, and summary require Storage listing. Workload machine identities cannot
manage volumes. There is no storage wait or resize command, or `cc-admin`
storage lifecycle command. See [Storage](../concepts/storage.md) and the
[named mount example](../examples/workloads/storage/README.md).

## Billing Manager

Billing reads use the signed-in Tenant from your token. The commands do not take
a Tenant ID:

```bash
cc-cli USERNAME TENANT billing control get
cc-cli USERNAME TENANT billing plan
cc-cli USERNAME TENANT billing usage
cc-cli USERNAME TENANT bl usage --compute --phase active
cc-cli USERNAME TENANT bl usage --storage --enrollment
cc-cli USERNAME TENANT billing statement current
cc-cli USERNAME TENANT billing statement list --limit 25
cc-cli USERNAME TENANT billing statement get STATEMENT-ID
cc-cli USERNAME TENANT billing statement history --statement-id STATEMENT-ID --limit 25
cc-cli USERNAME TENANT billing statement history --statement-id STATEMENT-ID --cursor NEXT-CURSOR
```

`bl plan` shows the effective capacity limits, including administrator increases.
The `Concurrent Limit` column combines CPU cores, memory GiB, and GPU accesses
with their units; it is separate from included billing-period usage.
`--verbose` also shows the original enrolled meter terms. JSON retains the
original `meterTerms` and includes the active limits as `effectiveCapacity`.

`usage` shows period-to-date monthly usage, resource overage, and provisioned
storage usage by default.

Every billing command accepts `-v` / `--verbose`; the `Details` metadata box
appears only when requested. Statement pagination cursors remain visible without
verbose output, and Statement resource quantities appear as a compact summary.

`bl control get` shows each resource as **Allowed** or **Blocked**, with its
reason, remaining allowance, and decision validity. Reservation uncertainty and
expired control snapshots are displayed separately. Use `--verbose` for decision
codes and timestamps, or `--json` for exact decimal quantities. See
[Resource Overage](../billing/usage.md#resource-overage) for allowance rules.

Use `--storage` to show only the storage reservation table, even with `--verbose`.
Use `--compute` to add compute reservations, and repeat
`--phase active|released|release_missing` to filter displayed reservations. A
phase filter by itself shows matching compute reservations. `--verbose` restores
all usage metadata and both reservation tables unless `--storage` is selected;
`--enrollment` also displays the current Tenant enrollment before usage unless
`--storage` is selected.

`statement current` adds resource quantities, operation attribution,
and completeness information. `statement list` and `statement get` read immutable
closed history; list accepts `--cursor` from the previous page. Use `--json` for
automation; resource quantities retain their exact decimal strings.
For `usage`, JSON always contains the full raw usage response, regardless of
display flags. With `--enrollment`, it is wrapped as `usage` plus `enrollment`.
The same commands and `bl` shorthand work in the interactive shell.

See [Understand billing usage](../billing/usage.md) for the meaning of included
usage, remaining allowance, actual resource overage, and each displayed
meter unit.

The Billing Manager client uses the public gateway at
`https://api.dphi.space/billing-manager` by default. Set `BILLING_MANAGER_URL`
only for an approved development endpoint. Billing reads require Billing Reader
access; Control Status requires the corresponding Usage Control permission. The
CLI derives Tenant identity from the signed-in token and never accepts a Tenant
override for these reads.

## Interactive terminal

`run exec` opens an interactive terminal in a running component:

```bash
cc-cli USERNAME TENANT run exec RUN-ID
cc-cli USERNAME TENANT run exec RUN-ID --component NAME -- /bin/bash
```

`--component` is required when the Run has more than one component. The command
after `--` defaults to `/bin/sh`. Your Tenant must have been granted terminal
access.

Run it directly from a terminal: it is not available in the interactive shell,
requires a terminal on stdin and stdout, and is not supported on Windows (use
WSL). `cc-cli` exits with the remote command's exit status. If the session ends
for another reason, such as the maximum session duration, it prints the reason
and a session ID for support, and exits `1`.

## Wait behavior

`run wait` and `build wait` poll every 5 seconds for at most 300 seconds by
default. Change these with `--interval` and `--timeout`.

A wait observes only. A timeout, Ctrl-C, or closed terminal does not cancel the
remote resource. Use `run cancel` or `build cancel` separately.

In the interactive shell, Ctrl-C stops the running command and returns to the
`cc-cli>` prompt. A command that changes state, such as `run create`, may
already have taken effect. At the prompt, Ctrl-C discards the current line; use
`quit`, `exit`, or Ctrl-D to leave the shell.

## Exit status

| Status | Meaning in one-shot mode |
| --- | --- |
| `0` | Command completed, or a wait reached `Succeeded`. |
| `1` | Request/authentication failure, wait timeout, or a wait reached `Failed` or `Canceled`. |
| `2` | Invalid command-line syntax or option value. |
| `130` | Interrupted with Ctrl-C. |

Getting a resource whose phase is `Failed` still exits `0` when the HTTP request
itself succeeds. Use the returned phase when writing automation.

## Credentials and local state

If `KEYCLOAK_PASSWORD` is unset, the client prompts without displaying the
password. The client never persists your password or tokens.

Observed Run and Build IDs are stored for completion in
`${XDG_CACHE_HOME}/omnicloud-cli/ids.json`, or
`~/.cache/omnicloud-cli/ids.json` when `XDG_CACHE_HOME` is unset. The cache is
scoped by Tenant ID and contains identifiers only.

Default URLs can be overridden for approved development environments with
`CUSTOMER_CONTROLLER_URL`, `DOWNLINK_SERVICE_URL`, `VLLM_BASE_URL`,
`BILLING_MANAGER_URL`, `KEYCLOAK_URL`, and related authentication variables. Normal pilot users should
use the supplied defaults.


## Command shorthands

Full names and aliases can be mixed in interactive and noninteractive commands.
Resource aliases are `a` (AI), `w` / `wl` (workload), `r` (run),
`b` (build), `i` (image), `s` (storage), and `bl` (billing).

Actions use their first letter: `l` list, `g` get, `c` create,
`u` update or uplink, `s` start, `h` history, `e` exec,
`w` wait, `m` models, `f` files, and `d` downlink.
For AI, `c` means chat. To resolve collisions, logs uses `lo` and cancel
uses `ca`.

Billing aliases are `c` control, `p` plan, `u` usage, and `s`
statement. Statement `c` means current. For example:

```text
cc-cli> wl c cuda docs/examples/gpu/cuda-multi.yaml
cc-cli> r l
cc-cli> r lo RUN-ID
cc-cli> bl p
cc-cli> bl u --storage
cc-cli> bl s c
```

Interactive builtins also accept `h` (help), `c` (clear), and `q`
(quit). Tab completion and contextual help recognize aliases.

### Ground Station Manager

Configure defaults in `$XDG_CONFIG_HOME/omnisat/config.json` (or
`~/.config/omnisat/config.json` when XDG_CONFIG_HOME is unset), or select a
file with `--config`. For example:

```json
{"gsm_url":"http://127.0.0.1:8000","username":"alice","tenant":"team-a","mode":"dev","error_policy":"fail","connection_timeout":15}
```

Run `cc-cli --dev --json workload list`. `--gsm-url`, `--username`, `--tenant`,
`--mode` and `--dev` override configuration; the original `USERNAME TENANT`
positionals remain supported. Set `KEYCLOAK_PASSWORD` or enter the password at
an interactive prompt. Never put passwords in the configuration file.

The CLI sends `X-GSM-Mode` on every HTTP request. GSM routes `/keycloak/` to
Keycloak and the other customer paths to the satellite gateway. Realistic mode
is the default and waits for fresh IDRS connectivity;
dev mode must be enabled by the operator. Error policy is stored for subsequent interactive queue behavior. Connection
timeout bounds pre-dispatch waiting as described below. Interactive exec over WebSocket
is not yet supported through GSM.

Interactive GSM sessions show a live communication status below the prompt.
The status is GSM's current observation: connected, disconnected, unknown, or
unreachable. In dev mode, direct access remains available independently of
the observed communication status. GSM does not currently predict the next
communication window.

### Realistic execution

Realistic GSM commands capture credentials at startup, poll `/gsm/status`, then
log in and execute when connected. Polling continues through unknown or stale
status. Dev mode skips this wait. Omit the command to open a sequential interactive
session after login succeeds. A submitted command waits for connected status;
Ctrl-C cancels that command and returns to the prompt. No background queue is used.

Connection waiting is unlimited by default. Set JSON `connection_timeout` to
`null` for unlimited or to positive seconds, or use `--connection-timeout SECONDS`.
Initial login gets its own budget. Each command gets a fresh budget shared by
its token refresh and all its requests; idle prompt time consumes none of it.
Connection waiting is separate from HTTP I/O timeouts. `--request-timeout SECONDS` or JSON
`request_timeout` controls the GSM HTTP timeout floor (default 120 seconds),
retaining longer operation-specific values. Progress goes to stderr.

A timeout before submission reports `Command not sent` and exits nonzero.
`Outcome unknown` means execution may have occurred but the response may have
been lost; the CLI exits nonzero and does not replay it. Definite authorization
and backend errors retain their original meaning. A definite 401 can refresh the
token once and repeat the rejected request. Compound commands can partially
complete; a later unsent request does not erase earlier execution.

Commands run sequentially with current authentication at dispatch. Streamed
uploads refused by a gate race are reported unsent rather than replaying a
consumed input stream.
