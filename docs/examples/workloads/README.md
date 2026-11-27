# Workload behavior examples

Use the rendered [run status](../../reference/cli-output.md#run-status),
[failed diagnostics](../../reference/cli-output.md#failed-component-diagnostics),
[program logs](../../reference/cli-output.md#program-logs), and
[cancellation](../../reference/cli-output.md#cancellation-acceptance) examples
to interpret the commands below.

These manifests demonstrate specific workload behaviors. They are reference
and diagnostic examples, not the recommended first-run path.

| Directory | Contents |
| --- | --- |
| `basic/` | Jobs, tenant-local services, and shared storage. |
| `diagnostics/` | Expected failures, denied image pulls, and egress policy checks. |
| `integrations/` | LLM, camera, and telemetry API checks from a workload. |
| `lifecycle/` | Temporary job endpoints, endpoint reuse, and log pagination. |
| [`storage/`](storage/README.md) | Named read-write mounts shared across components, with lifecycle and safe deletion. |

Read each manifest's header before submitting it. Some examples are expected to
fail, some require a single-tenant OmniCloud test environment, and service examples run until you
cancel them. The integration examples require the corresponding LLM inference,
historical telemetry, or imaging access for your tenant. Use a distinct
idempotency key for every intentional run:

```text
dphi> run create MANIFEST_PATH --idempotency-key UNIQUE_KEY
dphi> run get YOUR_RUN_ID
dphi> run logs YOUR_RUN_ID --component-name COMPONENT_NAME
dphi> run wait YOUR_RUN_ID --timeout 900
```
