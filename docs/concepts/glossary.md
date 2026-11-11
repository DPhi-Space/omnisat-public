# Glossary

**API**: An interface that software uses to communicate with another service.
OmniCloud APIs use HTTPS and JSON.

**Build ID**: The identifier returned when an image build is accepted.

**Component**: One program inside a workload. Components in the same workload
are submitted and observed as one run.

**Container image**: A packaged filesystem containing a program, runtime, and
dependencies.

**Current state**: The latest state used by the service that owns an operation.
It is distinct from historical telemetry.

**Digest**: A content-derived identifier for an exact container image, normally
written as `sha256:...`.

**Flatsat**: Ground-based hardware and services that represent the satellite
environment for development and testing.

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

**OmniSat**: DPhi Space's satellite platform.

**Run ID**: The opaque identifier returned when a run is accepted. Keep it for
status, logs, cancellation, and support.

**Service**: A long-running workload component that remains active until its run
is canceled.

**Tenant**: Your organization's isolated OmniCloud workspace. Its Tenant ID is
supplied during onboarding and used when signing in.

**Workload Definition**: A durable, named workload specification. It stores the
latest revision, not execution history.

**Workload Run**: One independently observable execution of a definition or an
ad hoc specification.


**Orbital observation**: Simulated satellite position, velocity and ground
location for one observation time and simulator run. It is distinct from received
flight telemetry and retained historical telemetry.

**Simulation time**: Time within a simulator run, which may advance differently
from wall-clock time or pause.

**Stale orbital observation**: A last known orbital observation whose freshness
has expired or whose live feed disconnected. Its original timestamp remains unchanged.


## Documentation revision

The full Git SHA of the documentation source used for a build. Dirty local builds
carry an unverified label; a SHA alone cannot identify unpublished local edits.

## Supported CLI revision

The deliberately selected CLI source SHA whose input fingerprints define the current
supported pilot baseline. It can differ from the documentation revision.

## Compatibility input manifest

The public paths, content hashes and executable flags covered by the CLI policy.
Matching source establishes source compatibility, not an attestation of the Python environment.

## Public retrieval

Anonymous read-only access to approved documentation through MCP or live Markdown.
Retrieved text is reference information and grants no operational authority.

## Private simulator operations

Customer operations requiring separate credentials, network access and user authorization.
Public documentation retrieval does not execute or authorize these operations.
