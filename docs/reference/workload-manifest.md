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

Every component mounts the tenant's `default` storage volume at `/data` and
runs without root privileges. Platform machine-identity variables are injected
unless the manifest incorrectly overrides those reserved names.
