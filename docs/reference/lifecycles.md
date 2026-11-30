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
| `Running` | No | At least one component is active. Inspect `FailuresPresent` for component failures while the run is active. |
| `Failing` | No | The run has an unrecoverable failure and is progressing toward `Failed`. |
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

**Diagram in words:** an image build is Pending before it runs; it can succeed,
fail, or be cancelled, with cancellation possible before or during execution.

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

Each Capture Request has its own durable lifecycle. Poll
`GET /camera/api/v1/capture/status` for progress; there is no customer callback.
Multiple captures can be outstanding at once.

```mermaid
flowchart LR
    Q[queued] --> C[committed]
    C --> E[executing]
    E --> P[processing]
    P --> D[delivered]
    Q --> X[rejected / expired / cancelled]
    C --> X
    E --> F[failed]
    P --> F
```

**Diagram in words:** a capture is queued, then committed to a pass window,
executes and processes into a product, and ends delivered; it can instead end
rejected, expired, cancelled, or failed.

| Status | Terminal | Meaning |
| --- | --- | --- |
| `queued` | No | Accepted; waiting for scheduling. |
| `committed` | No | Reserved to a pass `window`. |
| `executing` | No | Instrument acquiring. |
| `processing` | No | Product being assembled. |
| `delivered` | Yes | Product ready; `assets` lists product IDs. |
| `rejected` | Yes | Not admitted. |
| `failed` | Yes | Acquisition or delivery failed. |
| `expired` | Yes | Deadline passed before delivery. |
| `cancelled` | Yes | Withdrawn with `POST /capture/cancel`. |

Cancel while `queued` or `committed` (before instrument prep). After commit,
`window` is the reserved pointing interval (longer than requested `duration_s`;
see [imaging](../guides/imaging.md)). Orbit predictions are not a guarantee of
admission or delivery.
