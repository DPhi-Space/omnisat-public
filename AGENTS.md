# OmniSat public repository

- Start with [Getting started](docs/getting-started.md) for CLI setup, [Workloads](docs/guides/workloads.md) for Run behavior, and [Examples](docs/examples/README.md) for runnable manifests.
- Use the [OmniCloud CLI skill](skills/omnicloud-cli/SKILL.md) for customer workload tasks. Follow the [installation guide](docs/guides/agent-skill.md) to make it available in another project.
- Use Node 22 for docs checks. Run `npm ci`, `npm run docs:build`, `npm run test:content`, and `npm run test:mcp`. For approved example sources, refresh generated references with `npm run content:generate`. See [publication checks](scripts/AGENT_CONTENT.md).
