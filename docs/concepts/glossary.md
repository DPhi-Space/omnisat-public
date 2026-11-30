# Glossary

**Acceptance receipt**: The response confirming that a Run or Image Build
submission was accepted. Its phase describes the accepted request at that time.

**Operation**: One CLI submission, with a unique session-local ID and a mode
captured at submission.

**Selected mode**: REAL or DEV chosen for subsequent submissions in the current
CLI session. Changing it does not alter previously submitted operations.

**Captured mode**: The mode an operation keeps from submission through completion,
including waiting, cancellation, or a safe retry.

**Saved session**: A browser-approved sign-in the CLI can reuse on a later
launch. Use logout to revoke it.

**Command queue**: FIFO for eligible operations other than storage transfers.

**Uplink queue**: Independent FIFO for storage uploads.

**Downlink queue**: Independent FIFO for storage downloads.

**Active operation**: The operation executing or waiting in one queue. Each
mode queue permits one active operation; all six mode/type queues can progress
concurrently.

**API**: An interface that software uses to communicate with another service.
OmniCloud APIs use HTTPS and JSON.

**Build ID**: The identifier returned when an image build is accepted.

**Component**: One program inside a workload. Components in the same workload
are submitted and observed as one run.

**Container image**: A packaged filesystem containing a program, runtime, and
dependencies.

**Current state**: The latest state used by the service that owns an operation.
It is distinct from historical telemetry.

**Capture Request**: A workload request for the Camera Service to schedule
imaging for a target.

**Delivered product**: An imaging result available to retrieve, with a reported
size and checksum for verifying the retrieved bytes.

**Digest**: A content-derived identifier for an exact container image, normally
written as `sha256:...`.

**Softsat**: The ground-based simulator for spacecraft behavior.

**Historical telemetry**: Retained measurements and logs used for analysis. It
can lag or contain duplicates and must not drive current control decisions.

**Idempotency key**: A caller-supplied identifier for one accepting request.
Reusing it after an uncertain response prevents duplicate work while the
request claim is retained. Current claims expire seven days after terminal
completion.

**Image Build**: A finite operation that reads source from storage and publishes
a container image.

**Job**: A workload component intended to finish successfully or fail.

**OmniCloud**: The application platform used to build and run customer
workloads on OmniSat-compatible compute.

**OmniSat**: DPhi Space's spacecraft in orbit.

**Run ID**: The opaque identifier returned when a run is accepted. Keep it for
status, logs, cancellation, and support. If it is missing, see
[Recover a Run ID](../guides/workloads.md#recover-a-run-id).

**Service**: A long-running workload component that remains active until its run
is canceled.

**Storage mount**: The mapping that makes a Tenant storage volume available at
a path inside a workload component.

**Tenant**: Your organization's isolated OmniCloud workspace. Its Tenant ID is
supplied during onboarding and used when signing in.

**Workload Definition**: A durable, named workload specification. It stores the
latest revision, not execution history.

**Workload Run**: One independently observable execution of a definition or an
ad hoc specification.


**Orbital observation**: Simulated satellite position, velocity and ground
location for one observation time and simulator run. It is distinct from received
flight telemetry and retained historical telemetry.

**Mission time**: The time axis for spacecraft events such as image acquisition
and orbital observations. In Softsat, mission time follows the simulation clock.

**Host elapsed time**: The real duration between two events measured with a
monotonic clock on the host running the workload. Use it to measure compute
performance.

**Simulation time**: Time within a simulator run, which may advance differently
from wall-clock time or pause. See also **mission time**.

**Stale orbital observation**: A last known orbital observation whose freshness
has expired or whose live feed disconnected. Its original timestamp remains unchanged.
