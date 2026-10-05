# Workload manifest reference

A workload YAML file contains one top-level `spec` object:

```yaml
spec:
  components:
    - name: processor
      mode: job
      image: registry.dphi.space/tenant-a/example/image:v1
      command: ["python", "/app/main.py"]
      args: ["--input", "/data/input.bin"]
      env:
        - name: OUTPUT_PATH
          value: /data/results/output.json
      gpuRequest: 1
      ports:
        - name: http
          port: 8080
```

The server rejects unknown fields.

## Component fields

| Field | Required | Rules |
| --- | --- | --- |
| `name` | Yes | Unique in the workload; 1–63 lowercase letters, numbers, or hyphens; starts and ends with a letter or number. |
| `mode` | Yes | `job` for finite work or `service` for a long-running process. |
| `image` | Yes | A fully qualified approved image reference. Tenant-built images include the registry host and Tenant ID, for example `registry.dphi.space/tenant-a/demo/hello:v1`. |
| `command` | No | String array replacing the image's default entry point. |
| `args` | No | String array supplied as process arguments. |
| `env` | No | Literal environment variables with unique valid names. Do not place secrets here. |
| `gpuRequest` | No | A positive integer describing requested GPU capacity. It is not a reservation. |
| `ports` | No | Internal TCP endpoints exposed only within permitted platform networking. |
| `mounts` | No | Up to five explicit read-write volume mounts per component; see below. |

A specification must contain between one and ten components with unique names.
Environment variable names must begin with a letter or underscore and then use
letters, numbers, or underscores.

## Port fields

| Field | Required | Rules |
| --- | --- | --- |
| `name` | Yes | Unique in the component and follows the component-name format. |
| `port` | Yes | Integer from 1 through 65535. |

Port-bearing component names are tenant-wide endpoint names while active. Do
not run two port-bearing components with the same name at the same time.

## Mount fields

Omitting `mounts`, or using an empty list, preserves the implicit tenant
`default` volume at `/data`.
A non-empty explicit list replaces that implicit mount; it does not add mounts
on top of it. To use `default` in an explicit list, give it a descendant path
such as `/data/shared`.

```yaml
mounts:
  - volume: results
    path: /data/results
  - volume: default
    path: /data/shared
```

| Field | Required | Rules |
| --- | --- | --- |
| `volume` | Yes | Tenant volume name; 1–63 lowercase letters, numbers, or hyphens, starting and ending with a letter or number. Unique within the component. |
| `path` | Yes | At most 255 characters; a normalized, portable proper descendant of `/data`, not `/data` itself. Each segment uses only ASCII letters, numbers, `.`, `_`, or `-`; no empty, `.` or `..` segments, repeated separators, or trailing slash. |

All explicit mounts are read-write; there is no `readOnly` field. At most five
mounts are allowed per component. Paths must be unique and non-overlapping:
`/data/results` and `/data/results/archive` cannot coexist in one component.
The same volume may be mounted by different components, including at different
paths. See the [named mount example](../examples/workloads/storage/README.md).
Human-readable `workload get NAME` displays mounts for inspection.

Every component runs without root privileges. Platform machine-identity variables are injected
unless the manifest incorrectly overrides those reserved names.
