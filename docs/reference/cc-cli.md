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
| `run` | `r` | `list`, `history`, `create`, `get`, `logs`, `cancel`, `wait` |
| `build` | `b` | `create`, `list`, `history`, `get`, `logs`, `cancel`, `wait` |
| `image` | `i` | `list` |
| `storage` | `s` | `list`, `files`, `uplink`, `downlink` |
| `ai` | None | `models`, `chat` |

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

## Wait behavior

`run wait` and `build wait` poll every 5 seconds for at most 300 seconds by
default. Change these with `--interval` and `--timeout`.

A wait observes only. A timeout, Ctrl-C, or closed terminal does not cancel the
remote resource. Use `run cancel` or `build cancel` separately.

## Exit status

| Status | Meaning in one-shot mode |
| --- | --- |
| `0` | Command completed, or a wait reached `Succeeded`. |
| `1` | Request/authentication failure, wait timeout, or a wait reached `Failed` or `Canceled`. |
| `2` | Invalid command-line syntax or option value. |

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
`CUSTOMER_CONTROLLER_URL`, `SATELLITE_MANAGER_URL`, `VLLM_BASE_URL`,
`KEYCLOAK_URL`, and related authentication variables. Normal pilot users should
use the supplied defaults.
