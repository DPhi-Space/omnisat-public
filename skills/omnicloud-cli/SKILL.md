---
name: omnicloud-cli
description: Draft OmniCloud workload manifests, inspect Runs, or execute authorized workload, build, and storage workflows with omnicloud-cli.
---

# Use the OmniCloud CLI

## Establish the task

- For drafting, prepare local YAML and explain the proposed commands. Submit only when the user asks to run the workload.
- For inspection or execution, use the user's selected account, Tenant, and mode. Let the CLI use its default target. DEV bypasses communication waits where enabled. REAL is contact-dependent. Verify unclear scope before dispatch.
- Locate `omnicloud-cli` on PATH or use the absolute path to `run.sh` in an OmniSat checkout. Check command syntax with `--help`. The user completes browser sign-in in the CLI environment. Use the saved session and keep credentials and device codes out of prompts, logs, and manifests.
- Use an approved image and check feature permissions before relying on builds, transfers, GPU, LLM, telemetry, or imaging. Omitted mounts attach the default volume at `/data`. Keep inputs and outputs in a workload-specific directory. Check that a requested cancellation, update, or deletion applies to the user's resource.

## Draft and observe a small job

Save this as `hello.yaml` in the customer project:

```yaml
spec:
  components:
    - name: hello
      image: busybox:1.36
      mode: job
      command: ["sh", "-c", "echo 'Hello from OmniCloud'"]
```

For an authorized DEV run, replace the idempotency key placeholder. Use the same mode for follow-up reads.

```bash
omnicloud-cli --dev --json run create hello.yaml --idempotency-key YOUR_UNIQUE_KEY
omnicloud-cli --dev --json run get YOUR_RUN_ID
omnicloud-cli --dev run wait YOUR_RUN_ID --timeout 300
omnicloud-cli --dev --json run logs YOUR_RUN_ID
```

Use the returned Run ID. Acceptance means the request was recorded. Check the terminal phase, logs, and requested artifacts before reporting success. Choose a wait budget suitable for the workload and communication windows. A timed-out wait leaves the Run's outcome open.

Use `workload create NAME MANIFEST` to save a reusable definition and start its first Run. Use `workload start NAME` for a separate later Run and `workload update NAME MANIFEST` to update the definition for future Runs.

For an uncertain submission, inspect the known Run ID or reconcile it using active Runs and history in the same Tenant. If a retry is appropriate under the documented retention policy, repeat the exact submission with its original idempotency key. Use a new key for changed YAML or a separate Run. For authorized cancellation, verify terminal `Canceled` after the cancellation receipt.

Report the mode, resource IDs, final observed phase, and output paths. Identify any outcome still unknown.

## References

If an OmniSat checkout is available, read the local files below relative to that checkout's root. Use the published links when working from a standalone skill install.

| Topic | Local file | Published docs |
| --- | --- | --- |
| CLI setup and browser sign-in | `docs/getting-started.md` | [Getting started](https://omnisat.dphispace.com/docs/getting-started) |
| CLI commands and exit codes | `docs/reference/omnicloud-cli.md` | [CLI reference](https://omnisat.dphispace.com/docs/reference/omnicloud-cli) |
| Workloads, Run recovery, and idempotency | `docs/guides/workloads.md` | [Run workloads](https://omnisat.dphispace.com/docs/guides/workloads) |
| Manifest fields | `docs/reference/workload-manifest.md` | [Manifest reference](https://omnisat.dphispace.com/docs/reference/workload-manifest) |
| Feature availability | `docs/reference/capability-matrix.md` | [Capability matrix](https://omnisat.dphispace.com/docs/reference/capability-matrix) |
| Builds and file transfers | `docs/guides/image-builds-storage.md` | [Image builds and storage](https://omnisat.dphispace.com/docs/guides/image-builds-storage) |
| GPU, LLM, telemetry, and simulated imaging examples | `docs/examples/README.md` | [Examples](https://omnisat.dphispace.com/docs/examples/) |
