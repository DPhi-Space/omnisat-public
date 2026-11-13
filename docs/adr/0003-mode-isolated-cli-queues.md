# Mode-isolated CLI queues

## Decision

Supersedes the shared-mode FIFO ordering in [ADR 0002](0002-independent-cli-queues.md).
Commands, uplinks, and downlinks each have independent DEV and REAL FIFOs, with
one active operation per mode queue. An active REAL connectivity wait must not
prevent DEV work of the same type from executing. Submission-time mode capture,
operation-owned budgets, cancellation, and global operation IDs remain unchanged.

## Trade-offs

Six workers replace three shared workers. Strict FIFO applies within a mode
queue, rather than across both modes. Queues share tenant resources: customers
must order dependent work manually; there are no automatic barriers or file
conflict checks. Ground channel scheduling and availability remain authoritative.

Unknown outcomes and definite-error pauses belong to the owning mode queue.
Authentication remains shared: confirmed identity failure blocks new dispatch
globally without overwriting existing pauses or replaying work. Standalone login
replaces queue login, requires all active work to settle before replacing clients,
and preserves queued work. Explicit resume is required afterward. Password
retention and refresh-token expiry policies are unchanged.

## Interface

Pause, resume, and clear default to the selected mode; an omitted type means all
three types in that mode. Optional --mode dev|real|all selects other scopes, with
realistic accepted as an alias. List defaults to both modes in submission order;
cancel uses the globally unique ID. The four-row footer shows selected-mode
queues and counts other-mode active operations, pending operations, and paused
queues. Completion and failure messages identify captured mode and type.

## Verification

Exercise six simultaneous active operations, FIFO per mode/type, DEV bypass of
active REAL waits, isolated budgets and cancellation, scoped and global controls,
unknown outcomes, shared authentication recovery, and rendered-screen switching
and resizing. This changes the CLI only; it introduces no server wire API.
