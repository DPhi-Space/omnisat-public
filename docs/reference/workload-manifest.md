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
      cpu: "0.5"
      memory: "2"
      gpuRequest: true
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
| `cpu` | No | Positive plain decimal string in CPU cores; fractional values such as `"0.5"` are supported. Defaults to `"1"`. |
| `memory` | No | Positive plain decimal string in GiB, such as `"2"`. Defaults to `"1"`. |
| `gpuRequest` | No | Strict boolean: `true` requests one shared GPU access token; `false` or omission requests none. Integers are rejected. Access does not guarantee an exclusive physical GPU. |
| `ports` | No | Internal TCP endpoints exposed only within permitted platform networking. |
| `mounts` | No | Up to five additional read-write named volume mounts per component; see below. |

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

Every component always mounts the tenant `default` volume implicitly at `/data`,
including when `mounts` is omitted, null, empty, or non-empty. Explicit entries
add named volumes at `/pvc/<volume-name>`; they never replace the default mount.
Listing `default` explicitly is prohibited. Custom mount paths are not supported.

```yaml
mounts:
  - volume: results
  - volume: datasets
```

| Field | Required | Rules |
| --- | --- | --- |
| `volume` | Yes | Tenant volume name other than `default`; 1–63 lowercase letters, numbers, or hyphens, starting and ending with a letter or number. Unique within the component. |

All mounts are read-write; there is no `readOnly` field. Each explicit entry
contains only `volume`; `path` and other unknown fields are rejected. At most five
additional named mounts are allowed per component, besides the implicit default.
For example, `results` is always mounted at `/pvc/results`. The same volume may
be shared by different components at that same derived path.
See the [named mount example](../examples/workloads/storage/README.md).
Human-readable `workload get NAME` displays mounts for inspection.

Every component runs without root privileges. Platform machine-identity variables are injected
unless the manifest incorrectly overrides those reserved names.
