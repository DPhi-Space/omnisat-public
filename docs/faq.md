# FAQ

## Can I create a Tenant or add another user?

No. OmniCloud contacts provision Tenants, Tenant Users, network access, and capabilities.

## Does an accepted Run mean my code is executing?

No. `202 Accepted` means OmniCloud durably accepted the intent. Use the Run ID with `run get`, `run logs`, or `run wait` to observe materialization and execution.

## Can I use any public container image or package repository?

Not by default. Use approved Platform base images and Tenant registry images. Request approval before depending on another registry or package source.

## Does `gpuRequest` reserve a GPU?

No. It declares scheduler-visible capacity. A valid Run can remain pending with `GPUUnavailable` until suitable capacity is available.

## Is telemetry live spacecraft state?

No. Historical telemetry is for reports and analysis. Do not use it to make a current control decision.

## How long can I inspect a completed Run?

Terminal Run history is retained for seven days under the current Platform policy. Retrieve logs and artifacts promptly.

## What should I retry after an uncertain create response?

Retry the identical request with the same idempotency key. A new key can create independent work.
