# Examples

Nothing is submitted automatically. Check each example's status before relying
on it for pilot work.

| Example | Status | Result |
| --- | --- | --- |
| [First workload](../getting-started.md#run-your-first-workload) | Validation pending | Runs the approved PyTorch image and prints a completion message. |
| [Build and storage](build-storage/README.md) | Validated | Builds an image, runs it, writes an artifact to `/data`, and downloads the artifact. |
| [GPU workload](../guides/ai-gpu.md#request-gpu-capacity) | Validation pending | Requests one GPU unit and verifies CUDA from PyTorch. |
| [Historical telemetry](telemetry/README.md) | Experimental; validated | Queries retained battery data and logs, then saves the responses to `/data`. |
| [Imaging](imaging/README.md) | Experimental; validated on the single-tenant flatsat | Plans access, requests a synthetic capture, and saves its callback result to `/data`. |
| [Full-pipeline imaging CONOPS](conops-imaging/README.md) | Advanced single-tenant experiment; current validation pending | Builds a GPU image, captures and segments live imagery, characterizes the pass, generates a report, and requests relay downlink. |

The `ai models` and `ai chat` CLI commands are also validated; see
[AI inference and GPU workloads](../guides/ai-gpu.md). Relay downlink remains
unavailable for general customer use; its use in the full-pipeline CONOPS is an
explicit single-tenant flatsat exception.
