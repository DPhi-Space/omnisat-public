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
| `billing` | None | `control get`, `plan get`, `usage current`, `statement list`, `statement get` |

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
Creation does not wait for provisioning. Use `get NAME` to observe `phase` and
`accessPhase`: even `Bound` can have file access `Pending`, `Failed`, or `Ready`.
`list` defaults to 10 volumes and accepts page sizes from 1 to 10. It returns
an opaque `nextCursor` when another page is available.

Human-readable output shows lifecycle and summary tables; global `--json`
preserves structured API fields for automation. `workload get NAME` shows each
component's mounts, always including the implicit `default` at `/data`.
Explicit entries contain only `volume` and add named volumes at `/pvc/<volume-name>`.
Custom paths and explicit `default` entries are prohibited. JSON output preserves
the API response without adding implicit mounts or derived paths.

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
cc-cli USERNAME TENANT billing plan get
cc-cli USERNAME TENANT billing usage current
cc-cli USERNAME TENANT billing statement list --limit 25
cc-cli USERNAME TENANT billing statement get STATEMENT-ID
```

`statement list` accepts `--cursor` from the previous page. Use `--json` for
automation; monetary amounts and quantities retain their exact decimal strings.
The same commands work in the interactive shell under `billing`.

The Billing Manager client uses the public gateway at
`https://api.dphi.space/billing-manager` by default. Set `BILLING_MANAGER_URL`
only for an approved development endpoint. Control Status and Statement history
commands are available in the client ahead of their server routes; until those
routes are deployed, they return a server error. Billing Plan and usage reads
require Billing Reader access, which may also be unavailable until the platform
assigns that capability.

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
