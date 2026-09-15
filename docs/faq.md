# Frequently asked questions

## Is my workload running in orbit?

Not in the current controlled pilot. Pilot workloads run on the ground-based
flatsat. The interfaces are intended to support later flight environments, but
flatsat execution is not proof of in-orbit execution.

## Can I manage account access or add another user?

No. Access is supplied during controlled-pilot onboarding. Contact
[software@dphispace.com](mailto:software@dphispace.com) when access must change.

## Does an accepted Run mean my code is executing?

No. Acceptance means OmniCloud stored the request and assigned a Run ID. Use
`run get`, `run logs`, or `run wait` to observe later execution.

## Does `workload create` start a run?

Yes. It creates the named definition and accepts its first run together. Use
`workload start` later when you intentionally want another run.

## Can I use any public container image or package repository?

Not by default. Use approved base images and images in your tenant registry.
Workloads have restricted network access, so package runtime dependencies in
the image.

## Does `gpuRequest` reserve a GPU?

No. It declares required capacity. A valid run can remain `Pending` with
`GPUUnavailable` until suitable capacity becomes available.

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
