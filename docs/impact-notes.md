# Current impact notes

## Bounded documentation service requests

The documentation service now validates its public authority and browser Origin,
limits request sizes and concurrent work, and returns explicit 429 or 503
responses during overload. Clients should honor `Retry-After`. A document fetch
that exceeds the response limit directs the caller to retrieve a specific section;
authoritative document text is never truncated. Human pages and Markdown remain
available when operators intentionally disable MCP or its worker is recovering.

The supported CLI revision remains
`48f45516f34ae1e9e0be175a83ea97fa33b41d63`; no CLI migration is required.
Use the existing [agent onboarding](guides/agent-onboarding.md) and
[documentation status](documentation-status.md) workflow to retrieve current guidance.

## Agent onboarding and separate publication identities

### Affected behavior

Documentation and CLI revisions are now separate. A documentation-only change does
not require a CLI upgrade. Compatibility compares the actual source inputs, including
local edits and additional CLI files, against a deliberately pinned baseline.

### Supported CLI revision

`48f45516f34ae1e9e0be175a83ea97fa33b41d63`

### Migration and replacement guidance

Replace instructions requiring identical docs and CLI commits with the
[status and compatibility workflow](guides/agent-onboarding.md). Preserve local
edits and use a separate checkout when the source differs. No CLI behavior,
credentials, simulator operation or customer configuration is changed by retrieval.
An old conversation needs a new retrieval batch to obtain current guidance.

### Documentation links

- [Documentation status](documentation-status.md)
- [Agent onboarding](guides/agent-onboarding.md)
- [Getting started](getting-started.md)
- [CLI reference](reference/omnicloud-cli.md)

## Authoring and review checklist

For customer-visible CLI or workflow changes, add an impact note in this page with:

- affected behavior and the concrete change a returning customer must understand;
- the full supported CLI revision, updated deliberately after source acceptance;
- migration or replacement guidance that preserves customer edits;
- links to the current authoritative documentation.

Relevant changes require either a note or an explicit no-impact rationale in the
review record (`impact-review.json`, tied to the reviewed base revision and exact
changed paths). Cosmetic changes need no customer note; record their no-impact
rationale when the automated path check cannot distinguish them. Run
`python3 scripts/check_impact_notes.py --base BASE` before review. Reviewers must
check that the note actually explains the behavior; structural validation cannot
establish that its prose is complete or correct.

New runtime resources must enter the committed compatibility policy and checker.
Prepare provenance with `python3 scripts/prepare_publication.py --require-clean`
before Docker builds. CI checks source identity and validates the prepared public
build inputs before extraction. Local dirty builds are explicitly unverified.
Never copy Git history, credentials or private configuration into Docker.
