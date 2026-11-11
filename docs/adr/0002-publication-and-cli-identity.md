# ADR 0002: Separate documentation and supported CLI identities

Status: Accepted

## Context

Docs evolve independently of the single supported pilot CLI. Requiring equal Git
revisions forces unnecessary upgrades and misses local source edits. Public retrieval
must not imply access or authorization to private simulator operations.

## Decision

Publish the actual documentation SHA and a deliberately pinned supported CLI SHA.
Build the compatibility manifest from the pin, including Python runtime, build and
dependency metadata, shipped configuration and setup assets. Compare working files,
including executable flags and additional untracked inputs, with this manifest.
Uncertain provenance is unverified; docs-only commits can remain compatible.

Prepare Git provenance outside Docker, validate public build inputs, and render one
status record into HTML before extracting Markdown/MCP. Dirty builds are unverified.
Require matching status around retrieval batches, with at most three attempts and a
live Markdown fallback. Reference text conveys no permission to execute or disclose.

## Consequences

Customers preserve edits and can use a separate checkout for upgrades. Runtime
resource additions require explicit policy review. Impact notes or reviewed no-impact
rationales accompany relevant changes. The checker does not attest dependencies or
the whole Python environment. Deployment and live endpoint acceptance remain separate.

This ADR is outside the approved agent publication manifest.
