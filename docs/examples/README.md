# Examples

Nothing is submitted automatically. Check each example's status before relying
on it for pilot work.

| Example | Status | Result |
| --- | --- | --- |
| [First workload](../getting-started.md#run-your-first-workload) | Validation pending | Runs the approved PyTorch image and prints a completion message. |
| [Build and storage](build-storage/README.md) | Validated | Builds an image, runs it, writes an artifact to `/data`, and downloads the artifact. |
| [GPU workload](../guides/ai-gpu.md#request-gpu-capacity) | Validation pending | Requests one GPU unit and verifies CUDA from PyTorch. |
| [Historical telemetry](telemetry/README.md) | Experimental; validation pending | Queries retained battery data and logs, then saves the responses to `/data`. |
| [Single-tenant imaging](imaging/README.md) | Experimental; validation pending | Plans access, requests a synthetic capture, and saves its callback result to `/data`. |

The `ai models` and `ai chat` CLI commands are also validated; see
[AI inference and GPU workloads](../guides/ai-gpu.md). Relay-downlink will be
added only after its complete flatsat workflow passes validation.
