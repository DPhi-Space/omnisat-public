# Frequently asked questions

## Is my workload running in orbit?

The OmniCloud test environment is a ground-based environment for developing and testing
space applications. See [Space environment and simulation](concepts/space-environment.md)
for what it models today.

## How are communication and imaging requests scheduled?

They share spacecraft pointing and other resources. Priorities, arrival order,
compatible windows, and available resources all influence scheduling, so one
request can delay another. [Space environment and simulation](concepts/space-environment.md#shared-pointing-and-scheduling)
explains the current model.

## Can I manage account access or add another user?

No. Access is supplied during controlled-pilot onboarding. Contact
[software@dphispace.com](mailto:software@dphispace.com) when access must change.

## Does an accepted Run mean my code is executing?

No. Acceptance means OmniCloud stored the request and assigned a Run ID. Use
`run get`, `run logs`, or `run wait` to observe later execution.

Compare the CLI's [acceptance](reference/cli-output.md#run-acceptance),
[status](reference/cli-output.md#run-status), and
[log](reference/cli-output.md#program-logs) examples.

## Does `workload create` start a run?

Yes. It creates the named definition and accepts its first run together. Use
`workload start` later when you intentionally want another run.

## Can I install application dependencies?

Package dependencies into your application image for repeatable runs. Local
Python/pip and apt caches support installation, but may be empty or incomplete;
they do not imply unrestricted internet access or automatic availability of
uncached packages. Request a missing package, version, or special requirement
through [software@dphispace.com](mailto:software@dphispace.com).

## Does `gpuRequest` reserve a GPU?

No. It declares required capacity. A valid run can remain `Pending` with
`GPUUnavailable` until suitable capacity becomes available.

See the [rendered pending diagnostic](reference/cli-output.md#pending-capacity).

## Is telemetry live spacecraft state?

No. Historical telemetry can lag and contain duplicates. Use it for reports and
analysis, not current control.

## How long can I inspect a completed Run?

Terminal Run records are retained for seven days under current pilot policy.
Storage and log retention are separate; retrieve important evidence promptly.

## What should I retry after an uncertain create response?

Retry the identical request with the same idempotency key. A new key can create
independent work.

## Does a completed downlink session prove delivery?

No. Current pilot completion is inferred and can be attributed incorrectly.
Use a separately agreed confirmation mechanism when delivery must be proven.
