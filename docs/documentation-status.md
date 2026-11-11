# Documentation status

import PublicationStatus from '../src/components/PublicationStatus';

This build publishes separate documentation and supported CLI identities.
A newer documentation revision does not itself require a CLI upgrade. Only a
verified publication and a compatible source check establish the supported baseline.

Read [agent onboarding](guides/agent-onboarding.md) and the
[current impact notes](impact-notes.md) before generating commands.
The same public record is available at [/agent-content/status.json](https://omnisat.dphispace.com/agent-content/status.json).
The input manifest below includes paths, SHA-256 file digests and executable flags.

<PublicationStatus />
