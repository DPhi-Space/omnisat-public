# OmniCloud customer tools and documentation

This repository contains the customer documentation and `omnicloud-cli` command-line
client for the OmniCloud controlled pilot.

The client also exposes Tenant Billing Manager reads. Start with
[Understand billing usage](billing/usage.md), then see the
[`omnicloud-cli` reference](reference/omnicloud-cli.md#billing-manager) for commands and
availability requirements.

For Storage Volume lifecycle commands, capacity semantics, and deletion safety,
see [Storage](concepts/storage.md). The
[named mount example](examples/workloads/storage/README.md) complements the
[default-volume build workflow](guides/image-builds-storage.md).

OmniSat is DPhi Space's satellite platform. OmniCloud is the application
platform used to build and run containerized workloads on OmniSat-compatible
compute. The current flatsat is a ground-based environment for developing and
testing space applications. Learn how it models the spacecraft and shared
resources in [Space environment and simulation](concepts/space-environment.md).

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
[complete installation instructions](getting-started.md#install-omnicloud-cli) before
connecting.

## Provisioned storage reporting

See [Understand billing usage](billing/usage.md#reservation-based-quantities)
for provisioned storage quantities and reporting limits.

For the supported thor-devkit-01 release, see the [devkit pilot guide](guides/devkit-pilot.md).
