# OmniSat / OmniCloud: run your software on a satellite

> **Reading this on GitHub?** The documentation lives at
> **[omnisat.dphispace.com/docs](https://omnisat.dphispace.com/docs)**.
> The files in `docs/` are the source for that site. They use website features
> such as tabs, callouts, and embedded examples, which GitHub and editor
> previews can't display correctly.

## What is this?

Today you use the **OmniCloud test environment**. Softsat simulates the
spacecraft, including its orbit and communication links.

**OmniSat** is DPhi Space’s spacecraft in orbit. **OmniCloud** lets you run
containerized software on OmniSat-compatible compute. You describe what to run,
send it, follow its progress, and retrieve the results.

This repository contains:

- **`omnicloud-cli`**, the command-line client you use to talk to OmniCloud
  (in `src/`)
- **customer documentation** and **ready-to-run examples** (in `docs/`)

## Quick start

You need an OmniCloud account from onboarding, Git, and macOS, Ubuntu, Debian,
or Arch Linux (on Windows, use WSL).

```bash
git clone https://github.com/DPhi-Space/omnisat-public.git
cd omnisat-public
bash scripts/setup.sh   # installs the client and starts it
```

Next time, start the client with `./run.sh`.

Then follow **[Getting started](https://omnisat.dphispace.com/docs/getting-started)**.
It explains what is happening at every step while you send your first program
to the OmniCloud test environment.

## What's in the repository

| Path | What it is |
| --- | --- |
| `scripts/setup.sh` | Guided installer. It creates `.venv/` and starts the client |
| `run.sh` | Starts the installed client |
| `docs/` | Source of the documentation site |
| `docs/examples/` | Example workloads, from "hello world" to imaging and LLM inference |
| `src/omnicloud_cli/` | Source code of the client |
| `certs/` | Root certificate of the OmniCloud platform |

## Help

- Documentation: [omnisat.dphispace.com/docs](https://omnisat.dphispace.com/docs)
- Questions, access requests, and missing software packages:
  [software@dphispace.com](mailto:software@dphispace.com)
