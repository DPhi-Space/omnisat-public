# OmniCloud customer tools and documentation

This repository contains the customer documentation and `cc-cli` command-line
client for the OmniCloud controlled pilot.

The client also exposes Tenant Billing Manager reads. Start with
[Understand billing usage](billing/usage.md), then see the
[`cc-cli` reference](reference/cc-cli.md#billing-manager) for commands and
availability requirements.

OmniSat is DPhi Space's satellite platform. OmniCloud is the application
platform used to build and run containerized workloads on OmniSat-compatible
compute. The current pilot runs on the ground-based flatsat, which represents
the interfaces intended for later flight environments.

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
cc-cli --help
```

The client requires Python 3.12 or newer and is not published to PyPI. See the
[complete installation instructions](getting-started.md#install-cc-cli) before
connecting.

## Provisioned storage reporting

`bl usage` shows **Provisioned Storage Usage** separately from compute usage and overage.
Use `bl usage --storage` for each volume's provisioned GiB, elapsed hours, GiB-hours,
status, and observation/release timestamps. `--phase active` or `--phase released` filters
those details; the normal summary covers the whole current UTC period.

A 5-GiB provisioned volume held for 24 hours contributes 120 GiB-hours even when empty or
unattached. Workloads and mounts do not multiply it, and stored bytes do not change it.
The summary comes from durable observations, clipped to the usage period and Enrollment.
JSON retains exact decimal strings. Storage has no compute allowance or admission effect;
platform release ends its reservation. Customer volume creation, resizing, and deletion
remain outside this CLI's scope.
