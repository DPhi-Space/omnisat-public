# CLI output examples

These examples use fictional values rendered by the current CLI. They explain
what results look like; feature availability and validation status remain those
described in the individual guides. IDs, dates, model names, limits, and usage
are illustrative. Each command is independent unless its explanation says
otherwise; a sample `Pending` state does not predict the state you will receive.

Tables reflect 180-column terminals, or 240 columns for wide billing tables.
Scroll code blocks horizontally on smaller screens. The interactive workspace
adds command IDs around results and reflows them to fit its response pane.
JSON examples use one-shot commands. Real queue credentials and tokens are
never displayed.

import BillingUsage from '../_partials/cli-output/_billing-usage.md';
import BillingUsageJson from '../_partials/cli-output/_billing-usage-json.md';
import BillingDetails from '../_partials/cli-output/_billing-details.md';
import ComputeReservations from '../_partials/cli-output/_compute-reservations.md';
import StorageReservations from '../_partials/cli-output/_storage-reservations.md';
import UncertainReservation from '../_partials/cli-output/_uncertain-reservation.md';
import ReservationCorrection from '../_partials/cli-output/_reservation-correction.md';
import BillingControl from '../_partials/cli-output/_billing-control.md';
import BillingControlExpired from '../_partials/cli-output/_billing-control-expired.md';
import BillingPlan from '../_partials/cli-output/_billing-plan.md';
import BillingPlanVerbose from '../_partials/cli-output/_billing-plan-verbose.md';
import BillingControlVerbose from '../_partials/cli-output/_billing-control-verbose.md';
import BillingEnrollment from '../_partials/cli-output/_billing-enrollment.md';
import BillingStatement from '../_partials/cli-output/_billing-statement.md';
import BillingStatements from '../_partials/cli-output/_billing-statements.md';
import BillingClosedStatement from '../_partials/cli-output/_billing-closed-statement.md';
import RatingHistory from '../_partials/cli-output/_rating-history.md';
import RunAccepted from '../_partials/cli-output/_run-accepted.md';
import RunDetail from '../_partials/cli-output/_run-detail.md';
import RunPending from '../_partials/cli-output/_run-pending.md';
import RunFailed from '../_partials/cli-output/_run-failed.md';
import RunWait from '../_partials/cli-output/_run-wait.md';
import WaitProgress from '../_partials/cli-output/_wait-progress.md';
import RequestError from '../_partials/cli-output/_request-error.md';
import ExecSessionEnded from '../_partials/cli-output/_exec-session-ended.md';
import RunCancel from '../_partials/cli-output/_run-cancel.md';
import RunList from '../_partials/cli-output/_run-list.md';
import RunHistory from '../_partials/cli-output/_run-history.md';
import RunEmpty from '../_partials/cli-output/_run-empty.md';
import RunLogs from '../_partials/cli-output/_run-logs.md';
import GpuLogs from '../_partials/cli-output/_gpu-logs.md';
import WorkloadList from '../_partials/cli-output/_workload-list.md';
import WorkloadMounts from '../_partials/cli-output/_workload-mounts.md';
import BuildAccepted from '../_partials/cli-output/_build-accepted.md';
import BuildDetail from '../_partials/cli-output/_build-detail.md';
import BuildList from '../_partials/cli-output/_build-list.md';
import BuildHistory from '../_partials/cli-output/_build-history.md';
import BuildLogs from '../_partials/cli-output/_build-logs.md';
import Images from '../_partials/cli-output/_images.md';
import StorageCreate from '../_partials/cli-output/_storage-create.md';
import StorageGet from '../_partials/cli-output/_storage-get.md';
import StorageList from '../_partials/cli-output/_storage-list.md';
import StorageSummary from '../_partials/cli-output/_storage-summary.md';
import StorageDelete from '../_partials/cli-output/_storage-delete.md';
import StorageFiles from '../_partials/cli-output/_storage-files.md';
import StorageEmpty from '../_partials/cli-output/_storage-empty.md';
import StorageUplink from '../_partials/cli-output/_storage-uplink.md';
import StorageDownlink from '../_partials/cli-output/_storage-downlink.md';
import AiModels from '../_partials/cli-output/_ai-models.md';
import AiChat from '../_partials/cli-output/_ai-chat.md';
import Queue from '../_partials/cli-output/_queue.md';
import Help from '../_partials/cli-output/_help.md';
import QueueAuthentication from '../_partials/cli-output/_queue-authentication.md';
import QueueModeRefusal from '../_partials/cli-output/_queue-mode-refusal.md';
import TransferProgress from '../_partials/cli-output/_transfer-progress.md';

## Monthly usage and overage

CPU has used 13.00 of 10.00 included core-hours, leaving 3.00 overage and 2.00
of its 5.00 overage allowance. Memory overage is unlimited in this fictional
plan. The 5-GiB storage reservation held for 24 hours contributes 120.00 GiB-hours.

<BillingUsage />

## Exact JSON quantities

The JSON response retains exact decimal strings and reservations even when
normal human-readable usage output hides reservation tables.

<BillingUsageJson />

## Verbose evidence metadata

The Evidence Watermark appears in the `Details` section with `--verbose`.

<BillingDetails />

## Compute reservations

This reservation belongs to the Run ID in `Source Id`. Two CPU cores and four
GiB held for 390 minutes contribute 13 core-hours and 26 GiB-hours. The renderer
shortens the Reservation ID; use JSON to retain the complete identifier.

<ComputeReservations />

## Storage reservations

Storage accrues from provisioned size and elapsed time, independently of jobs
and actual bytes written. An empty release time denotes an unreleased volume.

<StorageReservations />

## Uncertain reservation evidence

`--phase release_missing` selects the uncertain reservation here. Compare `Yes`
with the normal `No`, and inspect its last confirmation and estimate boundary.

<UncertainReservation />

## Reservation corrections

The extra section records a correction's actor, reason, evidence, and rating
revision. This is an alternative corrected state of the example reservation.

<ReservationCorrection />

## Admission control

This fictional account can submit CPU work but GPU allowance is exhausted.
Uncertainty is reported separately from the admission decision.

<BillingControl />

## Verbose admission details

Verbose output includes the decision codes and validity timestamps. The
fictional clock for this example is 2026-11-05 at 10:00 UTC, before its expiry.

<BillingControlVerbose />

## Expired admission snapshot

An expired control snapshot blocks decisions even if individual meter allowances
would otherwise permit work. The timestamp here deliberately predates all examples.

<BillingControlExpired />

## Effective plan

Concurrent capacity is shown with units. These limits differ from monthly
allowances; administrator increases are reflected in the effective columns.

<BillingPlan />

## Enrolled versus effective limits

The same Plan with `--verbose` also shows original enrolled terms. The example
enrolled 2 CPU cores and 4 GiB; its effective capacity was raised to 4 cores and
8 GiB. These are concurrent limits, not monthly resource allowances.

<BillingPlanVerbose />

## Tenant enrollment

`--enrollment` displays enrollment before usage; this excerpt omits usage tables.

<BillingEnrollment />

## Current statement

The current Statement adds attribution and evidence assessment. This example
uses `--verbose` to include assessment metadata; `unassessed` does not establish
that the evidence is complete.

<BillingStatement />

## Closed statement list

`Next Cursor` means another page exists. The cursor shown is a fictional opaque
placeholder; use the actual returned value in `--cursor`.

<BillingStatements />

## Closed statement detail

The provenance records the selected revision's rating-history cutoff. Use
`--json` for its complete machine-readable document and content hash.

<BillingClosedStatement />

## Rating revision history

The selected Statement's history is paginated independently of the Statement list.

<RatingHistory />

## Run acceptance

`Pending` in the acceptance receipt is the phase at submission. A same-key
retry can return this receipt after the run has finished. Reuse the Run ID with
`run get` to read the current state, or with `run logs` to retrieve output.

<RunAccepted />

## Run status

The detail includes the source, timeline, component state, and conditions.

<RunDetail />

## Pending capacity

A GPU request can remain pending. This illustrates diagnostic formatting and
does not establish available GPU execution in your environment.

<RunPending />

## Failed component diagnostics

Inspect the component exit code and suggested remediation before retrying.

<RunFailed />

## Wait result

`run wait` prints the final state it observed; a timeout does not cancel work.

<RunWait />

## Wait progress

In one-shot mode, phase changes are written to stderr and the final result to
stdout. This combined view shows the messages in arrival order; repeated
observations of the same phase do not add another progress line.

<WaitProgress />

## Cancellation acceptance

This reply shows `Canceling`. An immediate reply can still show `Pending`.
Use `run wait` with the Run ID to observe the terminal state and confirm whether
the run reached `Canceled`.

<RunCancel />

## Active runs

The table identifies each run's source and component summary. Use the returned
cursor to continue if another page exists.

<RunList />

## Run history

Terminal history adds finish times. It has a separate retention window from files.

<RunHistory />

## Empty active runs

An empty list is a valid result, not a request failure.

<RunEmpty />

## Program logs

Each line has a timestamp and component name. This is the CLI wrapper around
the program's `OmniCloud workload completed` message. Log pages can have cursors.

<RunLogs />

## GPU program logs

This fictional log illustrates the `CUDA device:` message the GPU example
prints. The accelerator name is a placeholder and does not establish GPU
execution validation or available capacity.

<GpuLogs />

## Saved workload definitions

The revision identifies which saved specification future starts will use.

<WorkloadList />

## Workload mounts

The component sees the selected `results` volume at `/output`. Other definitions
can show `default (implicit)` at `/data`, or `none` for empty mounts.

<WorkloadMounts />

## Build acceptance

Save the Build ID to inspect the asynchronous build.

<BuildAccepted />

## Published build

A successful build includes the full tenant-qualified image and immutable digest.

<BuildDetail />

## Active builds

The image destination and current phase appear with the accepted timestamp.

<BuildList />

## Build history

Build history includes completion details and any confirmed digest.

<BuildHistory />

## Builder logs

The builder's program output uses the same timestamp/component format as run logs.

<BuildLogs />

## Registry images

The repository filter is tenant-relative. Digest, size, and push time describe
the published artifact.

<Images />

## Volume creation

Creation returns before provisioning and file access are ready.

<StorageCreate />

## Volume readiness

Check both `Phase` and `Access phase`. This later observation shows file access ready.

<StorageGet />

## Volume listing

Volume pagination is independent of run/build pagination.

<StorageList />

## Storage capacity summary

Quota includes the extra terminating volume here, while active requested capacity
excludes it. `Unavailable` is a missing policy value, not unlimited capacity.

<StorageSummary />

## Volume deletion

The response accepts deletion; it does not confirm that cleanup has completed.

<StorageDelete />

## Stored files

Paths are relative to the selected volume. The tree shows each file's size.

<StorageFiles />

## Empty file listing

An empty directory is a valid result.

<StorageEmpty />

<span id="upload-result" />

## Uplink result

The result identifies the selected volume, paths, and transferred byte count.

<StorageUplink />

<span id="download-result" />

## Downlink result

The local destination has been replaced successfully when the transfer completes.

<StorageDownlink />

## AI model catalog

`example-model` is fictional. Always select a model returned by your environment.

<AiModels />

## AI response

The sample response illustrates formatting; generated answers vary.

<AiChat />

## Queue and footer

The local command is pending; the footer's GEO ISL observation is separate from
DEV dispatch availability. This sequence shows submission, listing, and footer.

<Queue />

## Command help

The same help content is available in the interactive overlay or inline. The
example renders the storage command's help without terminal colors.

<Help />

## Authentication correction

An authentication failure in an open workspace pauses for explicit credential
correction. Undispatched operations remain pending; use `login`, then
`queue resume`. If startup authentication fails before the workspace opens,
correct the credentials and start the CLI again.

<QueueAuthentication />

## DEV mode refusal

For endpoints that disable DEV, a mode refusal preserves credentials and pauses
the undispatched command. Stable Thor allows DEV; this example covers other configurations.

<QueueModeRefusal />

## Request errors and correlation IDs

Preserve the HTTP status and correlation ID when contacting support. The URL and
correlation ID here are fictional, and the example performs no request.

<RequestError />

## Legacy terminal close messages

This format applies only to separately approved direct developer terminal
access. `run exec` remains unavailable through the customer service endpoint.
The session identifier helps support locate an interrupted session.

<ExecSessionEnded />

## Transfer progress

These are sequential footer snapshots, not extra permanent transcript lines.
An uplink waits at `confirming` until the service acknowledges it.

<TransferProgress />
