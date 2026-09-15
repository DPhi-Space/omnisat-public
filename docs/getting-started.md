# Getting Started

## Onboarding

Ask your OmniCloud contact for a Tenant ID, Tenant User username and password, approved network access, the Platform CA certificate, and any required capability. Customers cannot create Tenants or grant capabilities through `cc-cli`.

Install the CLI on Linux, then verify command help without authenticating:

```bash
python -m pip install -e .
cc-cli --help
```

Run this from the `omnisat-public` repository root. `omnicloud-cli` is a local package and is not published to PyPI.

For automation, provide the password through the environment rather than a command argument:

```bash
export KEYCLOAK_PASSWORD='...'
cc-cli <username> <tenant-id> --json workload list
```

The default gateway is `https://api.dphi.space`. Reach it through the network access supplied during onboarding, install the supplied CA in the Linux system trust store, and use normal HTTPS verification. Do not use `--insecure` except against an intentionally untrusted development endpoint.

## First Ad Hoc Run

From this repository, submit the finite example with a retry key you retain:

```bash
cc-cli <username> <tenant-id> run create docs/examples/minimal-workload.yaml \
  --idempotency-key first-run-001
cc-cli <username> <tenant-id> run wait <run-id>
```

Submission returns `202 Accepted`: the run ID proves durable acceptance, not that a container has started. Use `run get`, `run logs`, or `run wait` to observe it. If the network outcome is uncertain, repeat the same request with the same idempotency key; do not create a new key until you know the first request was not accepted.

Use `--json` for scripts. Progress from `run wait` is written to stderr and the final resource is written to stdout.
