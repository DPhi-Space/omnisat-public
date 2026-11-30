# Workload lifecycle

## Workloads and runs

A workload describes software you want OmniCloud to run. Its YAML specification
contains one to ten **components**. Each component selects a container image and
can provide a command, arguments, environment variables, network ports, and a
GPU request.

You can submit the specification directly for one ad hoc run, or save it as a
named **Workload Definition** for reuse. A **Workload Run** is one independently
tracked execution. Updating a definition changes only future runs.

*Ad hoc* workloads runs are one-off executions that do not need to keep a
Workload Definition blueprint in memory. It allows users to test a Workload
without polluting the Workload Definitions database.

## Component modes

Each component in a workload is either a `job` or a `service`:

| Mode | Runs as | Use it for |
| --- | --- | --- |
| `job` | A finite process | Batch processing, data analysis, or any task that exits when finished. OmniCloud does not automatically retry a failed job. |
| `service` | A long-running process | An API, callback receiver, or worker that remains active until you cancel the run. A service does not normally reach `Succeeded` by itself. |

You can combine both modes in one workload. For example, a `service` can receive a callback while a `job` processes the received data.

### TCP ports

Declare a named port when a component needs to expose a TCP endpoint for other workloads:

```yaml
spec:
  components:
    - name: callback
      mode: service
      image: registry.dphi.space/base/pytorch:25.08-py3
      ports:
        - name: http
          port: 8080
```

OmniCloud creates an internal endpoint named after the component. Declaring a
port does not publish it to the network or to another tenant. Endpoint names
are shared across your tenant, so **two active runs must not use the same name for
port-bearing components**. A job endpoint is temporary; a service endpoint lasts
until the service is stopped.

### Workload Definitions and Repeating work

A **Workload Definition** is a reusable blueprint, not a calendar schedule. OmniCloud does
not currently provide periodic or cron execution. Start the definition again
whenever you need another run.

:::info
Periodic and cronjob workloads are under designed and will be available in the future.
:::

## From request to result

Creating a **Workload Definition** with its first run, starting an existing definition, and
creating an ad hoc run are asynchronous. The returned Run ID means OmniCloud
accepted the request; it does not mean a component has started.

See [acceptance output](../reference/cli-output.md#run-acceptance),
[pending capacity diagnostics](../reference/cli-output.md#pending-capacity),
[successful status](../reference/cli-output.md#run-status), and
[failed component output](../reference/cli-output.md#failed-component-diagnostics).

```mermaid
flowchart LR
    P[Pending] --> R[Running]
    P --> C1[Canceling]
    R --> CP[Completing]
    R --> F1[Failing]
    R --> C1
    CP --> S[Succeeded]
    F1 --> F[Failed]
    C1 --> C[Canceled]
```

**Diagram in words:** accepted runs begin Pending, normally progress through Running
and Completing to Succeeded, and can instead fail or be cancelled while active.

`Unknown` can temporarily replace an active phase when OmniCloud cannot safely
determine the current state. It is not terminal; continue observing the run.

| Phase | Meaning | What you should do |
| --- | --- | --- |
| `Pending` | The run is accepted but one or more components cannot start yet. | Wait or inspect diagnostics such as missing credentials or GPU capacity. |
| `Running` | At least one component is active. | Read logs or continue waiting. |
| `Failing` | The run has an unrecoverable failure and is progressing toward `Failed`. | Inspect component diagnostics and continue observing the run. |
| `Completing` | Jobs finished and temporary endpoints are being removed. | Continue waiting. |
| `Canceling` | Cancellation was accepted and components are stopping. | Continue waiting. |
| `Succeeded` | All finite work and cleanup completed successfully. | Retrieve logs and artifacts. |
| `Failed` | The run cannot recover. | Inspect `run get` and `run logs`. |
| `Canceled` | Cancellation completed. | Confirm whether partial output is useful. |
| `Unknown` | Current state cannot be established safely. | Continue observing; contact support if it persists. |

A run can remain `Running` after a job fails while a service is still active.
Use `run get` to check the `FailuresPresent` condition and the component exit
code. Cancel the run when you are finished with the service.

Terminal run records are retained for seven days under current pilot policy.
This is separate from storage retention. Retrieve required logs promptly and
manage stored artifacts according to your pilot agreement.
