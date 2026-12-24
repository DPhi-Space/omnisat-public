# Run workloads

import RunAccepted from '../_partials/cli-output/_run-accepted.md';
import RunDetail from '../_partials/cli-output/_run-detail.md';
import WorkloadMounts from '../_partials/cli-output/_workload-mounts.md';

Start with the [OmniCloud programming model](../concepts/platform.md#the-programming-model)
for how images, components, Runs, and storage fit together. A workload
specification is YAML that describes the components OmniCloud will execute.

You can submit it in two ways:

- An **ad hoc run** executes the specification once and does not save a named
  definition.
- A [Workload Definition](../concepts/workload-lifecycle.md#workloads-and-runs)
  saves a named specification so you can update it and start it again later.

Use the interactive client in the examples below. Replace values beginning with
`YOUR_`.

## Run a one-off workload

Submit a YAML specification directly:

```text
dphi> run create docs/examples/minimal-workload.yaml --idempotency-key ad-hoc-001
```

The [idempotency key](#choose-idempotency-keys) identifies this submission so you
can retry the same request safely within the retention window. The
[acceptance receipt](../concepts/glossary.md) records the Run ID and the phase
at submission. This receipt example uses `first-run-001` as its key:

<RunAccepted />

Use the returned Run ID in the commands below. If you lose it, see
[Recover a Run ID](#recover-a-run-id).

Observe the run and inspect its output:

```text
dphi> run get YOUR_RUN_ID
dphi> run wait YOUR_RUN_ID
dphi> run logs YOUR_RUN_ID
```

Use an ad hoc run when you do not need to save or revise the specification.

A successful status observation can look like this:

<RunDetail />

See the [wait result](../reference/cli-output.md#wait-result) and
[program-log output](../reference/cli-output.md#program-logs) for the other commands.

## Create a reusable definition

Submit a named definition and its first Run together. Keep the Run ID and
idempotency key from the acceptance receipt. You can inspect the Run by ID
while the service is still saving the definition.

```text
dphi> workload create report docs/examples/minimal-workload.yaml --idempotency-key report-v1
```

### If the definition is still pending

Replace `YOUR_RUN_ID` with the ID from the receipt. Check the original Run
and the saved definition separately:

```text
dphi> run get YOUR_RUN_ID
dphi> workload get report
```

A `409 Conflict` that says **definition creation is pending** means the
service accepted the request and is still preparing the definition. The CLI
reports an error for this lookup. The first successful lookup of a fresh
definition normally shows revision `1`. Its first Run can still be `Pending`.

- Retry only `workload get report`. For example, wait 1, 2, 4 and 8 seconds,
  then keep the interval at 8 seconds. Stop after 30 seconds including request
  time. This is a suggested retry budget. Capacity and REAL contact waits can
  take longer.
- On older deployments, a `404` immediately after acceptance can occur during
  the same delay. Apply the bounded retry only if you have a matching receipt.
  Otherwise check the name, Tenant and spacecraft.
- If the Run fails or is canceled, inspect its status and conditions with
  `run get YOUR_RUN_ID`. A failed first Run can leave a saved definition.
  Concurrent submissions for one name can also leave a definition belonging
  to a different submission. Use your receipt to identify your own Run.
- If contact drops or the budget expires, keep the receipt. Check the same
  Run ID again when contact returns. If the definition remains unavailable,
  give support the name, Run ID and timestamps of both lookups.

Avoid repeating `workload create` to recover a delayed lookup. If the original
submission itself had an uncertain outcome, follow the
[idempotency guidance](#choose-idempotency-keys). Use `workload start` only
when you want a second, independent Run.

### Start, update or delete a saved definition

To start another run later from the current definition:

```text
dphi> workload start report --idempotency-key report-run-002
```

To replace the saved specification for future runs:

```text
dphi> workload update report path/to/updated-workload.yaml
dphi> workload start report --idempotency-key report-run-003
```

Updating a definition never changes a run that OmniCloud has already accepted.

Delete a saved definition with `workload delete NAME`. Use `--yes` in scripts or
queued commands. Previously accepted Runs and their billing records remain
available under their existing IDs. Deleting the definition removes its
references from Storage Volume deletion checks. Other definitions and active
Pods still protect their volumes. An accepted Run whose Pod has yet to start
may still need a referenced volume.

If the first Run is still materializing, wait for it to be created and retry.
A concurrent change may also require inspecting the latest definition before
retrying.

## Use an imported image

Follow [Import an uplinked Docker image](../reference/omnicloud-cli.md#import-an-uplinked-docker-image)
to publish the image to your Tenant registry. After the import reaches
`Succeeded`, copy its repository and digest into the component's `image` field.

```yaml
spec:
  components:
    - name: hello
      mode: job
      image: registry.dphi.space/YOUR_TENANT/examples/hello-world@sha256:YOUR_DIGEST
```

Replace `YOUR_DIGEST` with the hexadecimal part of the returned digest. The
digest keeps the workload pinned to the imported image when a tag changes.

## Select storage mounts

A [storage mount](../concepts/storage.md) exposes a volume at a path inside a component.
Omitted mounts retain the default volume at `/data`; an empty list attaches no persistent
storage. Explicit lists select all volumes and their paths, up to four per
component. To select another volume without changing application code, keep the
path fixed and change the volume name. See the
[manifest reference](../reference/workload-manifest.md#mount-fields) and
[named mount walkthrough](../examples/workloads/storage/README.md).

Human-readable `workload get NAME` shows the component mounts. A saved
definition referencing a volume protects it from deletion even after its run
finishes; update the definition to remove that reference before deleting.
Active Pods also block deletion. Lifecycle management is human-only and does
not grant listing or file-transfer permissions.

<WorkloadMounts />

## Find active and completed runs

`run list` shows active runs by default. `run history` shows terminal runs:

```text
dphi> run list
dphi> run history
dphi> run list --phase Running --phase Failing
```

Compare [active run output](../reference/cli-output.md#active-runs),
[terminal history](../reference/cli-output.md#run-history), and
[an empty active list](../reference/cli-output.md#empty-active-runs).

Terminal run records are retained for seven days. Save required evidence before
the record expires.

### Recover a Run ID

Connect to the same spacecraft and sign in to the same Tenant where you
submitted the Run. Use `run list` for active Runs, or `run history` for
completed, failed, or canceled Runs.

Match the accepted time, component name, and Workload Definition when one was
used. If the response includes a `nextCursor`, pass it to the same command with
`--cursor` to check the next page. Copy the **Run ID** and confirm it with
`run get YOUR_RUN_ID` before acting on it. Terminal records are retained for
seven days.

## Cancel a run

Cancellation is asynchronous. Ask OmniCloud to stop the run, then observe its
terminal state.

```text
dphi> run cancel YOUR_RUN_ID
dphi> run wait YOUR_RUN_ID
```

The immediate reply can still show `Pending`. The
[cancellation example](../reference/cli-output.md#cancellation-acceptance) shows
`Canceling`, another possible phase. A later `Canceled` confirms cancellation.
`run wait` exits with status `1` when it observes `Canceled`.

Partial files may remain in `/data`. Inspect them before deciding whether they
are safe to use.

## Choose idempotency keys

An idempotency key represents one request intent. If a create or start command
has an uncertain network result, repeat the exact command with the same key.
Never reuse that key for changed YAML or for a later run.

Within the retention window, a same-key retry can return the original acceptance
receipt. Its phase can be `Pending` after the run has finished. Use `run get`
with the returned Run ID to read the current state.

Deduplication is not permanent. Current internal request claims are removed
seven days after terminal completion, so an old key can eventually create new
work. Keep retries within the documented retention window.

The CLI generates a key when you omit one. For automation, provide your own and
store it with the operation record so a retry can reuse it.
