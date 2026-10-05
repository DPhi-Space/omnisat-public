# Run workloads

A workload specification can be used in two ways:

- An **ad hoc run** executes the specification once and does not save a named
  definition.
- A **Workload Definition** saves a named specification so you can update and
  start it again later.

Use the interactive client in the examples below. Replace values beginning with
`YOUR_`.

## Run a one-off workload

Submit a YAML specification directly:

```text
cc-cli> run create docs/examples/minimal-workload.yaml --idempotency-key ad-hoc-001
```

Keep the returned Run ID. Observe the run and inspect its output:

```text
cc-cli> run get YOUR_RUN_ID
cc-cli> run wait YOUR_RUN_ID
cc-cli> run logs YOUR_RUN_ID
```

Use an ad hoc run when you do not need to save or revise the specification.

## Create a reusable definition

`workload create` performs two actions together: it saves the named definition
**and starts its first run**.

```text
cc-cli> workload create report docs/examples/minimal-workload.yaml --idempotency-key report-v1
```

Do not immediately run `workload start` after this command unless you want a
second, independent run. Observe the first Run ID returned by `workload create`.

To start another run later from the current definition:

```text
cc-cli> workload start report --idempotency-key report-run-002
```

To replace the saved specification for future runs:

```text
cc-cli> workload update report path/to/updated-workload.yaml
cc-cli> workload start report --idempotency-key report-run-003
```

Updating a definition never changes a run that OmniCloud has already accepted.

## Select storage mounts

Every component always has the tenant `default` volume at `/data`, as in the
[build-storage example](../examples/build-storage/README.md). To add named
volumes, follow the [named mount walkthrough](../examples/workloads/storage/README.md).
Each component can have up to five additional read-write mounts, each containing
only `volume`. Named volumes appear at `/pvc/<volume-name>`; custom paths and
explicit `default` entries are prohibited. Volumes must be unique within each
component. Different components can share one volume at the same derived path.
See the [manifest reference](../reference/workload-manifest.md#mount-fields).

Human-readable `workload get NAME` shows the component mounts. A saved
definition referencing a volume protects it from deletion even after its run
finishes; update the definition to remove that reference before deleting.
Active Pods also block deletion. Lifecycle management is human-only and does
not grant listing or file-transfer permissions.

## Find active and completed runs

`run list` shows active runs by default. `run history` shows terminal runs:

```text
cc-cli> run list
cc-cli> run history
cc-cli> run list --phase Running --phase Failing
```

Terminal run records are retained for seven days. Save required evidence before
the record expires.

## Cancel a run

Cancellation is asynchronous. Ask OmniCloud to stop the run, then continue
observing until it becomes `Canceled`:

```text
cc-cli> run cancel YOUR_RUN_ID
cc-cli> run wait YOUR_RUN_ID
```

Partial files may remain in `/data`. Inspect them before deciding whether they
are safe to use.

## Choose idempotency keys

An idempotency key represents one request intent. If a create or start command
has an uncertain network result, repeat the exact command with the same key.
Never reuse that key for changed YAML or for a later run.

Deduplication is not permanent. Current internal request claims are removed
seven days after terminal completion, so an old key can eventually create new
work. Keep retries within the documented retention window.

The CLI generates a key when you omit one. For automation, provide your own and
store it with the operation record so a retry can reuse it.
