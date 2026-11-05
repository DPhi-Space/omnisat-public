# Use the imaging capability

The [imaging example](../examples/imaging/README.md) runs a standalone job that:

1. Searches orbit-service for target passes and orders a built-in catalog.
2. Submits an offline Capture Request through `/camera/api/v1/capture/create`.
3. Polls `/capture/status`, then fetches Product metadata and bytes through `/asset/read`.

Camera-service owns admission and scheduling. Orbit predictions do not guarantee
capture. Missing orbit predictions fall back to catalog order; camera-service
still validates each request. No callback endpoint is required.

Requests share spacecraft pointing with communications. See
[Space environment and simulation](../concepts/space-environment.md#shared-pointing-and-scheduling).

Results are stored under `/data/results/imaging` and retrieved with
`storage downlink`. The script verifies byte count and checksum before saving
an image. Use an operator-approved flatsat and keep independent copies.

For GPU segmentation and AI analysis, see the
[full-pipeline imaging CONOPS](../examples/conops-imaging/README.md).
