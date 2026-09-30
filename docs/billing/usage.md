# Understand billing usage

OmniCloud reports informational billing estimates over a UTC calendar-month
period. These alpha estimates explain usage and charges but do not determine
payment.

Use these commands for the current period:

```text
cc-cli> billing usage
cc-cli> billing statement current
```

`billing usage` shows period-to-date Monthly Usage and Overage Charges. Add
`--compute` to add compute reservation evidence, or `--storage` to display only
the storage reservation table. Use `--enrollment` for current
Tenant enrollment, or `--verbose` for all usage metadata and reservations. Use a
repeatable `--phase active|released|release_missing` filter to limit displayed
reservations; a phase filter without a reservation option shows compute
reservations.

`statement current` adds recurring, variable, and total charges, attribution,
completeness, and evidence gaps. Use `billing statement list` and `billing
statement get STATEMENT-ID` for immutable closed history.

The result is current through the displayed **Evidence Watermark**. Recent activity
after that timestamp may not appear yet. Use `--json` when exact decimal strings or
the complete machine-readable evidence are required.

## Reservation-based quantities

CPU, memory, and optional GPU quantities come from native Pod reservations, not
observed utilization. Billing begins when a Pod is scheduled and ends when its
release is observed. Image pulls, startup, idle time, failures, and cancellation
remain part of that scheduled interval. Accepted work that is queued or not yet
scheduled is free.

For each Pod, Billing Manager rounds a positive elapsed duration up once to a whole
minute and applies the same duration to every allocated resource:

```text
rounded hours = ceil(elapsed seconds / 60) / 60
quantity = allocated resource × rounded hours
```

A Pod with 2 CPU cores and 4 GiB of memory held for 20 seconds therefore contributes
2 CPU-minutes and 4 GiB-minutes. A replacement Pod or a sequential Build stage has
its own reservation and its own minimum minute.

OpenCost is not a billing source for CPU, memory, or GPU. It may still be used for
separate utilization reporting, but Billing Manager continues rating reservations
when OpenCost is unavailable.

Persistent storage is independent of compute. A provisioned 5-GiB volume existing
for 24 hours contributes 120 GiB-hours even when it is empty, unmounted, or no
workload is running. Deleting files does not release the reservation; platform
release of the volume ends it.

## Reservation evidence

The **Compute Reservations** table connects each Pod to its Run or Build, component,
resolved CPU, memory, and GPU allocations, rounded duration, and evidence state.
The **Storage Reservations** table shows each volume's provisioned size and lifetime.

An uncertain compute reservation means Billing Manager has not received a fresh
authoritative confirmation. After 15 minutes without confirmation, estimated
accrual is capped at the last confirmation and projected excess is reversed. The
table shows the last confirmation, estimate boundary, and any correction provenance.
Uncertainty is local to that reservation; it does not by itself deny other work.

## Meter identity and units

The first three columns identify what is measured:

| Column | Meaning |
| --- | --- |
| **Meter** | Resource being measured: `cpu`, `memory`, `gpu`, or `storage`. |
| **Resource Class** | Pricing category within a meter. For example, `thor-gpu` selects the rate and allowance for that GPU class. `—` means the term is not divided into resource classes. |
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

Storage has zero included allowance in the current Standard Plan, so all storage
quantity appears as overage. Storage charges remain separate from the compute
overage admission threshold and cannot block Runs or Builds.

## Overage Charges

The Overage Charges table explains what happens after an included allowance is
exhausted.

| Column | Meaning |
| --- | --- |
| **Overage** | Rated quantity beyond the included allowance. |
| **Unpriced Excess** | Excess the Plan does not permit Billing Manager to price, normally because overage is disabled for that meter. |
| **Price Per Unit** | Rate applied to priced overage. It does not apply to consumption covered by the allowance. |
| **Charge** | Period-to-date variable charge for priced overage. |

The basic calculations are:

```text
overage quantity = observed quantity - included used quantity
charge = priced overage quantity × price per unit
```

For an overage-enabled CPU meter with `10.00` included core-hours, `13.00`
observed core-hours, and a price of `0.05` per core-hour:

| Overage | Unpriced excess | Price per unit | Charge |
| ---: | ---: | ---: | ---: |
| 3.00 | 0.00 | 0.05 | 0.15 |

If overage is disabled, the same `3.00` excess is reported as **Unpriced
Excess**. Its charge remains zero. Recording unpriced excess makes the
unexpected consumption visible without treating it as billable usage.

## Why the current charge can be zero

When rated quantity remains below the included quantity, it is covered by the
included allowance. Overage and its charge remain zero even
though the table shows a price per unit.

For example:

```text
Included CPU:       24.65 core-hours
Rated CPU:           1.65 core-hours
Included CPU used:   1.65 core-hours
Remaining CPU:      22.99 core-hours
Overage CPU:         0.00 core-hours
Charge:              0.00
```

The recurring plan charge is separate from the variable overage charge. Read
`billing statement current` for the complete commercial position.

## Precision and displayed rounding

The tables display quantities and charges with two decimal places. Billing
Manager calculates with the full precision returned by the API, so subtracting
two displayed values can occasionally differ from another displayed value by
`0.01`. Use `--json` when exact decimal strings are required for automation.
