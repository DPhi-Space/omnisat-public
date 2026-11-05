# Use the imaging capability

**Pilot status: experimental; validated only on the single-tenant flatsat.**
The current camera API and callback path are not tenant-isolated and must not be
used in a multi-tenant environment.

The imaging workflow has three steps:

1. Ask when a target is expected to be accessible.
2. Request a capture.
3. Observe camera status and receive the result through a callback service.

Imaging requests share spacecraft pointing with communication requests. See
[Space environment and simulation](../concepts/space-environment.md#shared-pointing-and-scheduling)
when planning a capture.

Follow the [imaging example](../examples/imaging/README.md) for a
finite workload that performs all three steps and saves the result to `/data`.

For an advanced composition of live capture, GPU segmentation, a capture-window
record, an image description, and relay downlink, see the
[full-pipeline imaging CONOPS](../examples/conops-imaging/README.md). That
scenario is restricted to an explicitly approved single-tenant flatsat test and
is not evidence of multi-tenant support.

## Access planning

Access planning accepts one or more named latitude/longitude targets and a
planning horizon. It reports candidate start and end times, seconds until
access, and duration. A prediction is a plan, not a guarantee that capture will
succeed. Planning can be unavailable when mission time or the orbital scenario
is missing.

The example asks for windows over the next 86,400 seconds of mission time, the
maximum supported horizon. Up to 200 uniquely named targets can be submitted.

## Capture and callback

The example uses one port-bearing job as the callback receiver. It starts the
receiver before requesting capture and provides this tenant-internal URL:

```text
http://imaging-callback.tenant-a.svc.dphi.space:8080/capture
```

The namespace segment must match the Tenant ID. The example reads it from the
manifest's `TENANT_ID` environment variable; replace `tenant-a` before
submission.

The workload places the camera in `idle` before submitting the capture. After
the target enters an access window, the camera commands tracking, waits for
pointing convergence, exposes the image, and posts a JSON result to that URL.
The workload decodes `image_content_base64` and saves the JPEG separately from
its metadata.

## Current limitations

- The default flatsat configuration returns synthetic rather than live imagery.
- Capture tasks and captured-image records are lost on a camera-service restart.
- Only one capture task is current; a later request can replace a pending task.
- Callback delivery is best effort and is not retried or stored durably.
- Missing geometry, attitude, or altitude can record an exposure without
  retrieving an image.
- Incomplete commands can receive an `ok` response without creating work.
- Camera commands and callbacks have not passed multi-tenant isolation
  validation.

Treat the saved access plan, callback metadata, and image as experimental pilot
artifacts. Keep independent copies and retrieve them promptly because the
flatsat is a [volatile test environment](../concepts/space-environment.md).
