# Relay-downlink capability

**Pilot status: not available pending validation. Do not call the relay
downlink API from a customer workload except as part of an explicitly approved
single-tenant flatsat test.**

The intended workflow accepts a named message and callback URL, returns a
session ID, and lets the workload observe that session through `accepted`,
`queued`, `downlinking`, and `completed` states.

Communication requests share spacecraft pointing with imaging requests. See
[Space environment and simulation](../concepts/space-environment.md#shared-pointing-and-scheduling)
for the constraint and the factors that can affect timing.

## Current limitations

- Sessions are held only in service memory and disappear after a restart.
- Sessions are not currently isolated by tenant.
- `completed` is inferred from a shared relay counter and can be attributed to
  the wrong session.
- Completion is not proof that a specific message reached its destination.
- A null pointing observation does not prove that the spacecraft is at nadir.

Do not use the current interface as the sole delivery path for critical data.
The [full-pipeline imaging CONOPS](../examples/conops-imaging/README.md) exposes
the current behavior for an isolated acceptance test, but keeps every artifact
in tenant storage and does not treat `completed` as delivery proof. General-use
request documentation will be published only after tenant isolation, session
durability, and delivery semantics pass customer validation.
