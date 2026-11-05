# Lifecycle reference

Use this page when interpreting a status response. The task guides explain the
normal path in context.

For actual CLI presentation, see [run status](cli-output.md#run-status),
[pending diagnostics](cli-output.md#pending-capacity),
[failed components](cli-output.md#failed-component-diagnostics),
[cancellation acceptance](cli-output.md#cancellation-acceptance), and
[published build output](cli-output.md#published-build).

## Workload Runs

| Phase | Terminal | Meaning |
| --- | --- | --- |
| `Pending` | No | Accepted; waiting for runtime resources, credentials, or capacity. |
| `Running` | No | At least one component is active. |
| `Failing` | No | An unrecoverable component failure occurred and remaining work is stopping. |
| `Completing` | No | All jobs succeeded; temporary endpoints are being removed. |
| `Canceling` | No | Cancellation is accepted and resources are stopping. |
| `Succeeded` | Yes | Finite work and cleanup succeeded. |
| `Failed` | Yes | The run cannot recover. |
| `Canceled` | Yes | Cancellation completed. |
| `Unknown` | No | The platform cannot safely determine current state and continues reconciling. |

Component phases use the same names except `Completing`. Inspect every
component when a run fails; diagnostics can include reason, message,
remediation, and exit code.

## Image Builds

```mermaid
flowchart LR
    P[Pending] --> R[Running]
    P --> C1[Canceling]
    R --> S[Succeeded]
    R --> F[Failed]
    R --> C1
    C1 --> C[Canceled]
```

| Phase | Terminal | Meaning |
| --- | --- | --- |
| `Pending` | No | Accepted and waiting for the builder. |
| `Running` | No | The builder is reading the live source volume and building or publishing. |
| `Canceling` | No | Cancellation is accepted and the builder is stopping. |
| `Succeeded` | Yes | The registry confirmed an immutable image digest. |
| `Failed` | Yes | Build or registry confirmation failed. |
| `Canceled` | Yes | Cancellation completed. |
| `Unknown` | No | The platform cannot safely determine current state. |

Build jobs are not retried automatically. Build audit records and registry
artifacts have separate retention policies; a seven-day cleanup applies to
internal execution claims, not the published image.

## Imaging

Imaging does not expose the same durable phase model as runs and builds. The
status response contains one in-memory current task plus captured-image records.
A new capture can replace a pending task, and a restart clears this state.
Treat access windows as predictions and callbacks as best effort.

## Relay downlink

Observed session states are `accepted`, `queued`, `downlinking`, and
`completed`. Sessions are non-durable. `completed` is inferred from a shared
counter and is not destination-confirmed delivery.
