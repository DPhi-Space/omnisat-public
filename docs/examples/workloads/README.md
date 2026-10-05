# Workload behavior examples

These manifests demonstrate specific workload behaviors. They are reference
and diagnostic examples, not the recommended first-run path.

| Directory | Contents |
| --- | --- |
| `basic/` | Jobs, tenant-local services, and shared storage. |
| `diagnostics/` | Expected failures, denied image pulls, and egress policy checks. |
| `integrations/` | AI, camera, and telemetry API checks from a workload. |
| `lifecycle/` | Temporary job endpoints, endpoint reuse, and log pagination. |
| [`storage/`](storage/README.md) | Named read-write mounts shared across components, with lifecycle and safe deletion. |

Read each manifest's header before submitting it. Some examples are expected to
fail, some require a single-tenant flatsat, and service examples run until you
cancel them. The integration examples require the corresponding AI inference,
historical telemetry, or imaging access for your tenant. Use a distinct
idempotency key for every intentional run:

```text
cc-cli> run create MANIFEST_PATH --idempotency-key UNIQUE_KEY
cc-cli> run get YOUR_RUN_ID
cc-cli> run logs YOUR_RUN_ID --component-name COMPONENT_NAME
cc-cli> run wait YOUR_RUN_ID --timeout 900
```
