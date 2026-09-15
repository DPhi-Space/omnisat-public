# Glossary

**Tenant**: The customer isolation boundary. A customer token is scoped to one tenant.

**Tenant User**: The human identity that signs into `cc-cli` and makes interactive customer API calls for one Tenant.

**Default Workload Machine Account**: The non-human identity that OmniCloud supplies to workload code. It obtains short-lived tokens without exposing customer-managed client credentials.

**Workload Definition**: A durable named specification and its current revision. It is not execution history.

**Workload Run**: One independently observable execution of a definition or an ad hoc specification. Its accepted intent is immutable.

**Run ID**: The opaque identifier returned when a run is accepted. Save it for observation, logs, and cancellation.

**Image Build**: A one-shot operation that reads a tenant volume and publishes a container image. It has a Build ID and independent lifecycle.

**Capability**: A platform-approved entitlement attached to a tenant by OmniCloud. Customers consume, but do not administer, capabilities.

**Idempotency key**: A caller-supplied retry identity for an accepting request. Reusing it after an uncertain response avoids duplicate work.

**Current control state**: The live state a service uses to make a control decision. It is distinct from historical telemetry.
