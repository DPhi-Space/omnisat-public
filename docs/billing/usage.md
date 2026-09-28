# Understand billing usage

OmniCloud measures resource consumption over a UTC calendar-month billing
period. Run the following command to see the current period-to-date position:

```text
cc-cli> billing usage current
```

The result is current through the displayed **Evidence Watermark**. Recent
activity after that timestamp may not appear yet.

CPU and memory quantities come from observed consumption. Pod age, resource
requests, and resource limits do not directly determine the quantity. For
example, using an average of `0.1` CPU core for 10 hours produces `1.0`
core-hour.

## Meter identity and units

The first three columns identify what is measured:

| Column | Meaning |
| --- | --- |
| **Meter** | Resource being measured: `cpu`, `memory`, or `gpu`. |
| **Resource Class** | Pricing category within a meter. For example, `thor-gpu` selects the rate and allowance for that GPU class. `—` means the term is not divided into resource classes. |
| **Unit** | Quantity accumulated over time. |

The current units are:

| Unit | Meaning |
| --- | --- |
| `core_hour` | One CPU core used continuously for one hour. |
| `gibibyte_hour` | One GiB of memory used continuously for one hour. |
| `capacity_unit_hour` | One capacity unit of the named resource class for one hour. |

## Monthly Usage

The Monthly Usage table separates measured consumption from the allowance
included in the plan.

| Column | Meaning |
| --- | --- |
| **Included Quantity** | Allowance available for this billing period. The first period is prorated when enrollment starts partway through a month. |
| **Observed Quantity** | Total consumption measured for the period through the Evidence Watermark. |
| **Included Used Quantity** | Portion of observed consumption covered by the included allowance. |
| **Remaining Included Quantity** | Allowance still available before overage begins. |

For each meter, Billing Manager applies:

```text
included used = min(observed quantity, included quantity)
remaining included = included quantity - included used
```

Suppose a plan includes `10.00` core-hours and the platform observes `13.00`
core-hours:

| Included | Observed | Included used | Remaining |
| ---: | ---: | ---: | ---: |
| 10.00 | 13.00 | 10.00 | 0.00 |

The separate **Observed Quantity** and **Included Used Quantity** columns make
it possible to show both total consumption and how much of it the allowance
covered.

## Overage Charges

The Overage Charges table explains what happens after an included allowance is
exhausted.

| Column | Meaning |
| --- | --- |
| **Overage Quantity** | Observed consumption beyond the included allowance. |
| **Unpriced Excess Quantity** | Excess consumption that the plan does not permit Billing Manager to price, normally because overage is disabled for that meter. |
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
Excess Quantity**. Its charge remains zero. Recording unpriced excess makes the
unexpected consumption visible without treating it as billable usage.

## Why the current charge can be zero

When observed consumption remains below the included quantity, all of it is
shown as **Included Used Quantity**. Overage and its charge remain zero even
though the table shows a price per unit.

For example:

```text
Included CPU:       24.65 core-hours
Observed CPU:        1.65 core-hours
Included CPU used:   1.65 core-hours
Remaining CPU:      22.99 core-hours
Overage CPU:         0.00 core-hours
Charge:              0.00
```

The recurring plan charge is separate from the variable overage charge. Read
the enrolled plan and Usage Statement for the complete commercial position.

## Precision and displayed rounding

The tables display quantities and charges with two decimal places. Billing
Manager calculates with the full precision returned by the API, so subtracting
two displayed values can occasionally differ from another displayed value by
`0.01`. Use `--json` when exact decimal strings are required for automation.
