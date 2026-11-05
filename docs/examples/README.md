# Examples

Nothing is submitted automatically. Check each example's status before relying
on it for pilot work.

| Example | Status | Result |
| --- | --- | --- |
| [First workload](../getting-started.md#run-your-first-workload) | Validation pending | Runs the approved PyTorch image and prints a completion message. |
| [Build and storage](build-storage/README.md) | Validated | Builds an image, runs it, writes an artifact to `/data`, and downlinks the artifact. |
| [Named storage mounts](workloads/storage/README.md) | Reference; execution validation pending | Creates a volume, shares it between jobs at `/pvc/results` alongside default storage at `/data`, retrieves a file, and explains safe deletion. |
| [GPU workload](../guides/ai-gpu.md#request-gpu-capacity) | Validation pending | Requests one GPU unit and verifies CUDA from PyTorch. |
| [Historical telemetry](telemetry/README.md) | Experimental; validated | Queries retained battery data and logs, then saves the responses to `/data`. |
| [Imaging](imaging/README.md) | Experimental; validated on the single-tenant flatsat | Plans access, requests a synthetic capture, and saves its callback result to `/data`. |
| [Full-pipeline imaging CONOPS](conops-imaging/README.md) | Advanced single-tenant experiment; current validation pending | Builds a GPU image, captures and segments live imagery, records the capture window, describes the image, requests relay downlink, and shows the results on a local dashboard. |
| [AI workloads](ai/README.md) | Workload validation pending; burst requires approval | Calls hosted AI inference from one or five workload jobs. |
| [Advanced GPU](gpu/README.md) | Validation pending; capacity tests require approval | Exercises concurrent GPU jobs, a GPU service, and a camera/AI integration. |
| [Advanced image builds](image-builds/README.md) | Validation pending | Exercises cancellation, an approved package mirror, and same-tenant parent images. |
| [Workload behavior](workloads/README.md) | Reference and diagnostics | Covers services, shared storage, expected failures, egress, endpoints, and log pagination. |
| [Tool-calling data agent](agent/README.md) | Local example; workload validation pending | Uses an AI model, schema embeddings, and bounded read-only SQL over synthetic data. |

The `ai models` and `ai chat` CLI commands are also validated; see
[AI inference and GPU workloads](../guides/ai-gpu.md). Relay downlink remains
unavailable for general customer use; its use in the full-pipeline CONOPS is an
explicit single-tenant flatsat exception.
