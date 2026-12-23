---
slug: /overview
---

# OmniCloud customer tools and documentation

This repository contains the customer documentation and `omnicloud-cli` command-line
client for the OmniCloud controlled pilot.

Today you use the **OmniCloud test environment**. Softsat simulates the
spacecraft, including its orbit and communication links.

**OmniSat** is DPhi Space’s spacecraft in orbit. **OmniCloud** lets you run
containerized software on OmniSat-compatible compute. You describe what to run,
send it, follow its progress, and retrieve the results.

If you have received pilot access, begin with [Getting started](getting-started.md).
It explains how to install the client, connect, run a small workload, and read
the result without assuming previous OmniCloud knowledge.

## Local installation

From the repository root, create an isolated Python environment and install the
client:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
omnicloud-cli --help
```

The client requires Python 3.12 or newer and is not published to PyPI. See the
[complete installation instructions](getting-started.md#install-and-sign-in) before
connecting.

## Billing and storage

The client also exposes Tenant Billing Manager reads. Start with
[Understand billing usage](billing/usage.md), then see the
[`omnicloud-cli` reference](reference/omnicloud-cli.md#billing-manager) for commands and
availability requirements.

For Storage Volume lifecycle commands, capacity semantics, and deletion safety,
see [Storage](concepts/storage.md). The
[named mount example](examples/workloads/storage/README.md) complements the
[default-volume build workflow](guides/image-builds-storage.md).

## Provisioned storage reporting

See [Understand billing usage](billing/usage.md#reservation-based-quantities)
for provisioned storage quantities and reporting limits.

If you used an earlier pilot launcher, see [Updating an earlier pilot setup](guides/devkit-pilot.md).
