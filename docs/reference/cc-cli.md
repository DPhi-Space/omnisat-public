# `cc-cli` Reference

```text
cc-cli USERNAME TENANT [--json] [--insecure] [COMMAND]
```

Omitting `COMMAND` starts an interactive shell. `--json` emits one final result to stdout; waits emit phase changes to stderr. `--insecure` disables TLS verification and is unsafe outside intentional development use.

| Resource | Commands |
| --- | --- |
| `workload` / `wl` | `list`, `get`, `create`, `update`, `start` |
| `run` / `r` | `list`, `history`, `create`, `get`, `logs`, `cancel`, `wait` |
| `build` / `b` | `create`, `list`, `history`, `get`, `logs`, `cancel`, `wait` |
| `image` / `i` | `list` |
| `storage` / `s` | `list`, `files`, `uplink`, `downlink` |
| `ai` | `models`, `chat` |

`run` and `build` accepting commands accept `--idempotency-key`. List and log commands accept opaque `--cursor` values returned as `nextCursor`; repeat `--phase` to filter. `run wait` and `build wait` default to a 300-second timeout and 5-second interval.

Run `cc-cli USERNAME TENANT RESOURCE ACTION --help` for argument and limit details without authenticating.
