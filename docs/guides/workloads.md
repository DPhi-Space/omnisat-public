# Workloads

Use a Workload Definition for a durable, named specification; use an ad hoc run for a one-off. Both documents contain a top-level `spec` object.

```bash
cc-cli <user> <tenant> workload create report docs/examples/minimal-workload.yaml \
  --idempotency-key report-v1
cc-cli <user> <tenant> workload start report --idempotency-key report-run-001
cc-cli <user> <tenant> run create docs/examples/minimal-workload.yaml \
  --idempotency-key ad-hoc-001
```

Each accepting command returns before work starts. Save the Run ID, inspect diagnostics with `run get <run-id>`, read paginated output with `run logs <run-id>`, and use `run wait <run-id>` for a bounded terminal-state wait. A wait observes only; it does not cancel on timeout or interruption.

To stop work, issue `run cancel <run-id>`, then continue observing until a terminal phase. Failed components expose their reason, message, remediation, and exit code when available.

Use a generated idempotency key only when an interactive retry key is acceptable. In automation, provide one explicitly and retain it with the deployment record. Reusing a key with different intent is a conflict, not an update.
