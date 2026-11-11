# Local documentation and MCP checks

The documentation site and `/mcp` are one application. The publication manifest
approves the agent corpus; existing website routes remain available independently.
Only navigation-linked documents that are neither draft nor unlisted can enter
the corpus. Example source files need an explicit generated-reference entry.

Run from the repository root with Node 22:

```bash
npm ci
npm run content:check
npm run docs:build
npm run test:content
npm run test:mcp
npm run test:hardening
docker build -t omnisat-docs:mcp-local-test .
bash scripts/test-docs-container.sh omnisat-docs:mcp-local-test
bash scripts/test-docs-container.sh omnisat-docs:mcp-local-test load
```

After editing an approved example source, run `npm run content:generate` and
include its updated reference page in the change. The build checks freshness,
extracts approved rendered pages through plugin 2.7.2, and generates both the
MCP bundle and `/agent-content/index.json` from that corpus. Markdown exports
are build artifacts; do not commit a second copy under `static/`.

Plugin 2.7.2 collapses repeated blank lines inside extracted code fences.
The approved-source indexer verifies the extracted block against the approved
source, restores its exact whitespace, and delegates to the upstream local
indexer. This happens before the documents and search index are written.

The Docker build runs the content and HTTP suites under Node 22. The serving
image installs production dependencies from the separate runtime lockfile,
generated with `--legacy-peer-deps` to omit build-time peer packages. A test
requires identical build/runtime dependency pins; the runtime Zod peer is explicit. The
container test verifies that Docusaurus, webpack, and MDX tooling are absent.

The final container test uses a temporary internal Docker network with no host
published port, UID 101, a read-only root, dropped capabilities, no privilege
escalation, one CPU, 256 MiB memory, and 64 MiB temporary storage. It tests
the internal-network configuration, records memory usage and the image ID, verifies SIGTERM, and
removes its containers and network afterward. A second local container runs the
HTTP client on that same isolated network, mounting only the test script,
publication manifest, and explicitly approved example files read-only. It does
not deploy anything.

For interactive local use, build first, then run `node server.mjs`. The default
port is 8080; `PORT` and `DOCS_BUILD_DIR` override local settings. In production
the server accepts only `DOCS_PUBLIC_HOST` (default
`omnisat.dphispace.com`) and the exact HTTPS `DOCS_PUBLIC_ORIGIN`; it never
trusts forwarded-address headers. A missing Origin is valid for CLI clients.
`DOCS_LOCAL_TEST_MODE=true` is solely for loopback tests and must not be used in
the deployment profile.

`/readyz` is available only after the actual MCP handler has initialized its
local index. Set `DOCS_MCP_ENABLED=false` through deployment configuration to
make `/mcp` return 503 while static documentation and readiness remain
available. The bundle files under `/mcp/` are private to the process and return
HTTP 404.

The server validates all limits at startup. Defaults are 16 KiB headers, 1 MiB
MCP requests and responses, 8 MiB static responses, a five-second header
timeout, ten-second body/MCP/write timeouts, 64 connections, four concurrent
MCP requests, 32 concurrent static responses, and bounded aggregate and
socket-peer token buckets. The documented `DOCS_*` environment names in
`docs-server-config.mjs` are the deployment interface; zero, malformed, and
inconsistent values fail startup. The upstream MCP handler is isolated in one
worker and can restart no more than once per ten seconds. Its output is drained
without exposing arbitrary upstream text in application logs.

Four of the 64 connection slots are reserved from ordinary application sockets
(`DOCS_HEALTH_CONNECTION_RESERVE=4`). Health requests bypass the rate and peer
budgets. Incomplete headers have a five-second absolute deadline. This reserve
does not guarantee availability when all sockets are occupied before HTTP
headers arrive; ingress-level connection protection remains a deployment concern.

Container smoke acceptance sends the production Host header and keeps local-test
mode disabled. Its exhaustive corpus run uses explicitly elevated test budgets;
the separate `load` mode uses unchanged production defaults for 600 seconds at
one CPU and 256 MiB. It alternates normal traffic with MCP overload, requires
health/static responses within two seconds and successful MCP recovery, and
checks memory, restart and shutdown state. `DOCS_EVIDENCE_DIR` selects the output
directory for sanitized latency, configuration, image, resource and network
evidence. Internal Docker networking is evidence for this local test only;
Kubernetes policy acceptance requires attributable controls on the deployment.

The HTTP acceptance suite covers protocol revisions `2025-03-26`, `2025-06-18`
and `2025-11-25`, including search, page fetch and section fetch for each.
Its six fixed search cases require expected pages in the first three results.
These replace the unavailable original feasibility queries; the suite prints
observed ranks so local and container runs can be compared.
