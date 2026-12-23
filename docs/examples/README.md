# Examples


| Example | Result |
| --- | --- |
| [First workload](../getting-started.md#run-your-first-workload) | Runs the approved PyTorch image and prints a completion message. |
| [Build and storage](build-storage/README.md) | Builds an image, runs it, writes an artifact to `/data`, and downlinks the artifact. |
| [Named storage mounts](workloads/storage/README.md) | Creates a volume, shares it between jobs at `/pvc/results` alongside default storage at `/data`, retrieves a file, and explains safe deletion. |
| [GPU workload](../guides/ai-gpu.md#request-gpu-capacity) | Requests one GPU unit and verifies CUDA from PyTorch. |
| [Historical telemetry](telemetry/README.md) | Queries retained spacecraft roll and tenant logs, then saves the responses to `/data`. |
| [Imaging](imaging/README.md) | Selects a target, polls a Capture Request, and saves its verified Product to `/data`. |
| [Full-pipeline imaging CONOPS](conops-imaging/README.md) | Builds a GPU image, captures and segments live imagery, records the capture window, describes the image, saves the results in tenant storage. |
| [LLM workloads](llm/README.md) | Calls hosted LLM inference from one or five workload jobs. |
| [Advanced GPU](gpu/README.md) | Exercises concurrent GPU jobs, a GPU service, and a camera and LLM integration. |
| [Advanced image builds](image-builds/README.md) | Exercises cancellation, an approved package mirror, and same-tenant parent images. |
| [Workload behavior](workloads/README.md) | Covers services, shared storage, expected failures, egress, endpoints, and log pagination. |
