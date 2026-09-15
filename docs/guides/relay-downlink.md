# Relay-downlink capability

**Pilot status: not available pending validation. Do not call the relay
downlink API from a customer workload.**

The intended workflow accepts a named message and callback URL, returns a
session ID, and lets the workload observe that session through `accepted`,
`queued`, `downlinking`, and `completed` states.

## Current limitations

- Sessions are held only in service memory and disappear after a restart.
- Sessions are not currently isolated by tenant.
- `completed` is inferred from a shared relay counter and can be attributed to
  the wrong session.
- Completion is not proof that a specific message reached its destination.
- A null pointing observation does not prove that the spacecraft is at nadir.

Do not use the current interface as the sole delivery path for critical data.
The request schema and runnable example will be published only after tenant
isolation, session durability, and delivery semantics pass customer validation.
