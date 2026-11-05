# Imaging example

For the enclosing workload's CLI output, see [run acceptance](../../reference/cli-output.md#run-acceptance),
[status](../../reference/cli-output.md#run-status),
[program logs](../../reference/cli-output.md#program-logs),
[file listings](../../reference/cli-output.md#stored-files), and
[downlink results](../../reference/cli-output.md#downlink-result).
These are workload/transfer formats, not camera API status examples.

This finite workload hosts an internal callback endpoint, requests an access
window for Lausanne, submits a capture, waits for the callback, and stores:

- `/data/results/imaging/access-plan.json`
- `/data/results/imaging/capture.json`
- `/data/results/imaging/capture.jpg`

The default camera configuration returns a small synthetic JPEG. The result is
useful for validating the workflow, not for proving that live imagery was
acquired.

## 1. Uplink the application

From the repository root in an interactive `cc-cli` session:

```text
dphi> storage uplink default docs/examples/imaging/capture.py examples/imaging/capture.py
```

## 2. Review the target

Replace the example `TENANT_ID` value `tenant-a` with the Tenant ID you use to
sign in. The camera runs outside your tenant namespace and needs that value to
resolve the callback endpoint.

The manifest uses Lausanne as an example target. Edit `TARGET_NAME`,
`TARGET_LAT`, and `TARGET_LON` if you need another location. Access planning
searches up to 24 hours of mission time.

## 3. Submit and observe the workload

```text
dphi> run create docs/examples/imaging/workload.yaml --idempotency-key imaging-001
dphi> run get YOUR_RUN_ID
dphi> run wait YOUR_RUN_ID --timeout 86400
dphi> run logs YOUR_RUN_ID --component-name imaging-callback
```

The job remains active while it waits for an access window and callback. If it
is no longer useful, cancel it explicitly:

```text
dphi> run cancel YOUR_RUN_ID
dphi> run wait YOUR_RUN_ID
```

Run only one copy of this example at a time. The callback component's internal
endpoint name is shared across the tenant and will conflict with another active
`imaging-callback` component.

## 4. Retrieve the result

After the Run reaches `Succeeded`:

```text
dphi> storage files default results/imaging
dphi> storage downlink default results/imaging/access-plan.json ./access-plan.json
dphi> storage downlink default results/imaging/capture.json ./capture.json
dphi> storage downlink default results/imaging/capture.jpg ./capture.jpg
```

Callback delivery is best effort and is not retried. A camera-service restart
forgets the capture task, and a missing callback eventually fails this workload
with a timeout. The current camera API and callback path are not tenant-isolated;
do not run this example in a multi-tenant environment.
