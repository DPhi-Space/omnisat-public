# OmniCloud Customer Client

`omnicloud-cli` is the Linux-first customer CLI for submitting and observing OmniCloud workloads, image builds, tenant storage, and AI inference through the customer gateway: `https://api.dphi.space`.

It is for existing customer tenants. It does not provision tenants, manage entitlements, expose administrative commands, or require cluster access. Documentation intentionally contains no internal addresses, credentials, or infrastructure instructions.

Start with [Getting Started](getting-started.md), then read the [concepts](concepts/README.md), use the [workload guides](guides/workloads.md), and consult the [`cc-cli` reference](reference/cc-cli.md). Runnable, finite examples are in [examples](examples/README.md). Common questions are collected in the [FAQ](faq.md).

## Install

```bash
python -m pip install -e .
cc-cli --help
```

Run this from the `omnisat-public` repository root. `omnicloud-cli` is distributed from this repository and is not published to PyPI. Python 3.12+ and a Linux shell are supported. Your OmniCloud contact provides the approved network path and Platform CA certificate; your system trust store must trust that certificate chain.
