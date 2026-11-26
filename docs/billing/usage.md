# Understand billing usage

import ComputeReservations from '../_partials/cli-output/_compute-reservations.md';
import StorageReservations from '../_partials/cli-output/_storage-reservations.md';
import UncertainReservation from '../_partials/cli-output/_uncertain-reservation.md';
import ReservationCorrection from '../_partials/cli-output/_reservation-correction.md';
import BillingUsage from '../_partials/cli-output/_billing-usage.md';
import RatingHistory from '../_partials/cli-output/_rating-history.md';

OmniCloud reports allocated resource quantities and independent compute
allowances over a UTC calendar month. Concurrent capacity is a separate limit.

Use these commands for the current period:

```text
dphi> billing usage
dphi> billing statement current
```

`billing usage` shows period-to-date Monthly Usage, Resource Overage, and
Provisioned Storage Usage. Add
`--compute` to add compute reservation evidence, or `--storage` to display only
the storage reservation table. Use `--enrollment` for current
Tenant enrollment, or `--verbose` for all usage metadata and reservations. Use a
repeatable `--phase active|released|release_missing` filter to limit displayed
reservations; a phase filter without a reservation option shows compute
reservations.

`statement current` adds operation attribution, completeness, and evidence gaps. Use `billing statement list` and `billing
statement get STATEMENT-ID` for immutable closed history.

The result is current through the **Evidence Watermark**, displayed with
`--verbose`. Recent activity
after that timestamp may not appear yet. Use `--json` when exact decimal strings or
the complete machine-readable evidence are required.

## Reservation-based quantities

For the commands above, compare [default usage](../reference/cli-output.md#monthly-usage-and-overage),
[enrollment](../reference/cli-output.md#tenant-enrollment),
[verbose metadata](../reference/cli-output.md#verbose-evidence-metadata),
[current Statements](../reference/cli-output.md#current-statement), and
[closed Statement output](../reference/cli-output.md#closed-statement-list).

CPU, memory, and optional GPU quantities come from native Pod reservations, not
observed utilization. Billing begins when a Pod is scheduled and ends when its
release is observed. Image pulls, startup, idle time, failures, and cancellation
remain part of that scheduled interval. Accepted work that is queued or not yet
scheduled contributes no compute quantity.

For each Pod, Billing Manager rounds a positive elapsed duration up once to a whole
minute and applies the same duration to every allocated resource:

```text
rounded hours = ceil(elapsed seconds / 60) / 60
quantity = allocated resource × rounded hours
```

A Pod with 2 CPU cores and 4 GiB of memory held for 20 seconds therefore contributes
2 CPU-minutes and 4 GiB-minutes. A replacement Pod has its own reservation and its own minimum minute. Build
validation and building share one native Pod and one reservation.

Persistent storage is independent of compute. A provisioned 5-GiB volume existing
for 24 hours contributes 120 GiB-hours even when it is empty, unmounted, or no
workload is running. Deleting files does not release the reservation; platform
release of the volume ends it. User volume resizing is currently not supported.

## Reservation evidence

The **Compute Reservations** table connects each Pod to its Run or Build, component,
resolved CPU, memory, and GPU allocations, rounded duration, and evidence state.
The **Storage Reservations** table shows each volume's provisioned size and lifetime.

<ComputeReservations />

Here `Source Id` identifies the Run and `Component` identifies `hello`. The
390 rounded minutes at 2 CPU cores contribute 13 core-hours; 4 GiB of memory
over the same interval contribute 26 GiB-hours. `No` means this reservation is
not marked uncertain. Reservation IDs are shortened in the table; use JSON for
their complete values.

<StorageReservations />

The active `default` reservation has 5 provisioned GiB over 24 hours, yielding
120 GiB-hours. Its release timestamp is empty because it is still active.

An uncertain compute reservation means Billing Manager has not received a fresh
authoritative confirmation. After 15 minutes without confirmation, estimated
accrual is capped at the last confirmation and projected excess is reversed. The
table shows the last confirmation, estimate boundary, and any correction provenance.
Uncertainty is local to that reservation; it does not by itself deny other work.

This alternative state illustrates `release_missing`, the uncertainty indicator,
and the confirmation/estimate timestamps:

<UncertainReservation />

## Meter identity and units

The first three columns identify what is measured:

| Column | Meaning |
| --- | --- |
| **Meter** | Resource being measured: `cpu`, `memory`, `gpu`, or `storage`. |
| **Resource Class** | Resource category within a meter. `—` means the term is not divided into resource classes. |
| **Unit** | Quantity accumulated over time. |

The current units are:

| Unit | Meaning |
| --- | --- |
| `core_hour` | One allocated CPU core held for one hour. |
| `gibibyte_hour` | One allocated GiB of memory, or one provisioned GiB of storage, held for one hour. |
| `capacity_unit_hour` | One capacity unit of the named resource class for one hour. |

## Monthly Usage

The Monthly Usage table separates measured consumption from the allowance
included in the plan.

| Column | Meaning |
| --- | --- |
| **Included** | Allowance available for this billing period. The first period is prorated when enrollment starts partway through a month. |
| **Observed** | Total rated reservation quantity through the Evidence Watermark. |
| **Remaining Included** | Allowance still available before overage begins. |

For each meter, Billing Manager applies:

```text
included used = min(observed quantity, included quantity)
remaining included = included quantity - included used
```

Suppose a plan includes `10.00` core-hours and reservations produce `13.00`
core-hours:

| Included | Observed | Remaining |
| ---: | ---: | ---: |
| 10.00 | 13.00 | 0.00 |

The **Observed** and **Remaining Included** columns show total consumption and
how much allowance is still available.

Storage is reported separately as provisioned GiB-hours. It has no included or
overage allowance and cannot block Runs or Builds.

## Resource Overage

The CLI separates Monthly Usage and Resource Overage into two tables:

<BillingUsage />

CPU overage is `3.00`, its allowance is `5.00`, and remaining overage is `2.00`.
The memory meter displays `Unlimited` for its enabled unlimited overage.

Actual overage is the observed quantity above the included allowance. It remains
visible even when overage is disabled or a finite admission allowance is exhausted.
CPU, memory, and GPU have independent budgets.

| Column | Meaning |
| --- | --- |
| **Overage** | Observed quantity beyond the included allowance. |
| **Allowance** | Additional quantity permitted for new submissions. Enabled unlimited overage has no finite allowance. |
| **Remaining Overage** | Remaining finite additional quantity, or an unbounded value for enabled unlimited overage. |

Disabled overage denies new work requiring an exhausted meter. Enabled finite
overage permits new work until that meter's included and additional quantities are
exhausted. Enabled unlimited overage still enforces authorization, fresh control,
and concurrent capacity limits. Running and already accepted queued work continues.

## Corrections and immutable history

When a reservation has correction evidence, the CLI adds a section such as:

<ReservationCorrection />

Use `billing statement list` and `billing statement get STATEMENT-ID` to inspect
closed revisions. A later correction appends a new revision; earlier documents
and their canonical content hashes remain unchanged. `--verbose` shows Statement
metadata and `--json` returns the complete document, including correction provenance.

## Statement provenance and rating history

New closed Statements use `schemaVersion: 2`. Resource basis, attribution,
corrections, and `usageAdjustments` remain in the document. The complete rating
history is available separately; `provenance.ratingHistory` records its period,
`throughRatingVersion`, and `throughRatingRevisionId` cutoff. Documents without
`schemaVersion` are legacy format 1 and keep their original embedded
`ratingRevisions`, document content, and hash.

Routine storage confirmations leave unchanged historical months untouched.
Historical storage observations are capped at month-end, and later releases are
excluded from that month's state. A genuine correction appends a revision while
preserving every earlier document and archival acknowledgement.

Inspect one page of supporting Rating Revisions:

```text
dphi> billing statement history --statement-id STATEMENT-ID --limit 25
dphi> billing statement history --statement-id STATEMENT-ID --cursor NEXT-CURSOR
dphi> billing statement history --statement-id STATEMENT-ID --json
```

Omit `--statement-id` to inspect your Tenant's history across periods. History is
ordered by UTC period and rating version. Each invocation fetches one page;
the default limit is 25 and the permitted range is 1–100. Use the displayed next
cursor with the same Statement selection to continue. Selected-revision history
stops at its immutable cutoff, even after later evidence or corrections arrive.
`--json` preserves the exact returned page or Statement document.

<RatingHistory />

Use the actual returned cursor for the next page; `example-next-page` is a
fictional placeholder. The example's `Rating Version` is distinct from a closed
Statement's revision number. Compare a
[closed revision's output](../reference/cli-output.md#closed-statement-detail).

## Precision and displayed rounding

See [exact JSON output](../reference/cli-output.md#exact-json-quantities) for
unrounded decimal strings and complete identifiers. The
[verbose metadata example](../reference/cli-output.md#verbose-evidence-metadata)
shows where to read the Evidence Watermark.

The tables display quantities with two decimal places. Billing
Manager calculates with the full precision returned by the API, so subtracting
two displayed values can occasionally differ from another displayed value by
`0.01`. Use `--json` when exact decimal strings are required for automation.

## Customer alpha walkthrough

1. Read `bl plan` and compare CPU, memory, and GPU included quantities, overage
   modes, and concurrent limits. A finite CPU example allows 100 included
   CPU-hours plus 20 additional CPU-hours; unlimited overage has an explicit null
   limit. Included and finite overage allowances are prorated for the first month.
2. Read `bl control get` before submitting a Run or Build. Every requested compute
   resource must be eligible; CPU-only work can remain eligible after GPU exhaustion.
3. Read `bl usage` and `bl usage --storage`. Existing provisioned volumes report
   GiB-hours even when no workload is attached. Compute accrual begins at scheduling.
4. If a finite allowance is exhausted, an administrator can approve an audited
   current-month resource grant. Read `bl control get` again after projections refresh.
   Grants expire at UTC month-end; monthly Plan allowances renew without rollover.
5. Read `bl statement current` for attribution and evidence gaps. After an audited
   correction, compare reservation provenance and corrected quantities. Read
   `bl statement list` and `bl statement get STATEMENT-ID` for immutable closed
   revisions; prior revision hashes remain unchanged and new revisions are exported
   independently.
