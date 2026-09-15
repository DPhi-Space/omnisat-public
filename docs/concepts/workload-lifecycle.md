# Workload Lifecycle

Creating a definition with its first run, starting a definition, and creating an ad hoc run are asynchronous acceptance operations. A successful `202 Accepted` means OmniCloud durably accepted the intent and assigned a Run ID; scheduling and materialization happen later.

Runs progress through `Pending`, `Running`, and possibly `Completing`, then one terminal phase: `Succeeded`, `Failed`, or `Canceled`. `Completing` is active: useful work is done, but finite job endpoint cleanup is still being confirmed. `run wait` waits through it.

A named Workload Definition stores the latest revision only. Updating it affects later runs, never an already accepted run. An ad hoc run has no durable definition.

Port-bearing job components can receive a finite component-name endpoint while they run. Component names can collide, so wait for a prior run to become terminal before reusing a callback component name.

Terminal runs are retained for 7 days, which is current Platform policy. Retrieve required logs and artifacts before that retention period expires.
