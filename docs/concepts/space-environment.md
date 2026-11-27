# Space environment and simulation

The OmniCloud test environment is a ground-based environment for developing and testing
space applications. It reproduces spacecraft behavior on the ground, and its
simulation fidelity is continually improving.

:::danger Volatile test environment — retrieve important data
Treat the OmniCloud test environment as a volatile development and test environment, not
reliable storage. Keep independent copies of important input and test data, and
retrieve output and downlink files promptly. Data may be lost during resets,
maintenance, or updates. Backups and recovery are not guaranteed.
:::

## Softsat clock

The standard Softsat clock runs at 1×. While the simulator is running, one
second of [mission time](glossary.md) advances per second of real time.
The rate describes how fast the clock advances. The simulator's starting
timestamp determines where mission time begins, and mission time stops
advancing while the simulator is paused.

## Communication in REAL mode

In **REAL** mode, the client follows simulated communication availability.
Communication windows, timing, and data rates will become more representative
of flight conditions as the system develops.

:::warning
Current values are not flight-performance guarantees.
:::

**DEV** mode is available to pilot users for developing in the OmniCloud test environment.

## Shared pointing and scheduling

**Attitude means where the spacecraft points.** Pointing is a particularly
scarce shared resource. Keeping the communications antenna aligned for GEO ISL can
conflict with aiming a camera at a requested location.

Requests from different customers share those resources. One request can delay
another, including across communication and imaging tasks. Priorities, arrival
order, compatible windows, and resource availability influence scheduling.
There is no promised strict first-in-first-out order or fixed delay.

```mermaid
flowchart TB
    C[Communication request\nIDRS antenna alignment] --> P{Shared spacecraft\npointing}
    I[Imaging request\nCamera target alignment] --> P
    P --> S[Scheduling outcome\nA request may wait]
```

**Diagram in words:** communication and imaging both need the same spacecraft
pointing resource. Their requests therefore enter shared scheduling, where either can wait.

*This diagram explains the shared-pointing constraint. It is not a guaranteed
scheduling algorithm.*

Operations planning and scheduling are still evolving, so these behaviors may
change.
