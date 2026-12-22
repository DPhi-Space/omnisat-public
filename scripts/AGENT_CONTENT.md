# Local documentation and MCP checks

The documentation site and `/mcp` are one application. The publication manifest
approves the agent corpus; existing website routes remain available independently.
Only navigation-linked documents that are neither draft nor unlisted can enter
the corpus. Example source files need an explicit generated-reference entry.

Run from the repository root with Node 22:

```bash
npm ci
npm run docs:build
npm run content:check
npm run test:content
npm run test:mcp
docker build -t omnisat-docs:mcp-local-test .
bash scripts/test-docs-container.sh omnisat-docs:mcp-local-test
```

Approved example reference pages are generated automatically by `npm run docs:start`
and `npm run docs:build`. To regenerate manually, run `npm run content:generate`.
Keep changes to the original sources and publication manifest in Git. Generated
reference pages are ignored. The build checks freshness,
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
outbound denial, records memory usage and the image ID, verifies SIGTERM, and
removes its containers and network afterward. A second local container runs the
HTTP client on that same isolated network, mounting only the test script,
publication manifest, and explicitly approved example files read-only. It does
not deploy anything.

For interactive local use, build first, then run `node server.mjs`. The default
port is 8080; `PORT` and `DOCS_BUILD_DIR` override local settings. `/readyz` is
available only after the actual MCP handler has initialized its local index.
The bundle files under `/mcp/` are private to the process and return HTTP 404.

The server is an initial local implementation. Production release still requires
Host and supplied-Origin validation, abuse controls, bounded concurrency, and an
independent MCP disable switch. Agent onboarding and supervised imaging
acceptance are separate follow-up work.

The HTTP acceptance suite covers protocol revisions `2025-03-26`, `2025-06-18`
and `2025-11-25`, including search, page fetch and section fetch for each.
Its six fixed search cases require expected pages in the first three results.
These replace the unavailable original feasibility queries; the suite prints
observed ranks so local and container runs can be compared.
