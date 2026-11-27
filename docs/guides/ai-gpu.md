# LLM inference and GPU workloads

import RunPending from '../_partials/cli-output/_run-pending.md';
import GpuLogs from '../_partials/cli-output/_gpu-logs.md';

LLM inference and GPU execution are separate capabilities:

- **LLM inference** sends a request to a model already served by OmniCloud.
- **GPU execution** starts your own workload component with requested GPU
  capacity.

The [full-pipeline imaging CONOPS](../examples/conops-imaging/README.md)
combines both with imaging and stored results as an advanced
simulator experiment.

## Call an LLM from a workload

Use the workload’s injected machine identity to authenticate, list models with
`GET /vllm/v1/models`, and pass an ID from the catalog to
`POST /vllm/v1/chat/completions`. See the [LLM workload examples](../examples/llm/README.md)
for a complete request. Some models accept images alongside text.

## Request GPU capacity

The runnable candidate in `docs/examples/gpu-workload.yaml` requests one GPU
access token and verifies that PyTorch can see a CUDA device:

```yaml
spec:
  components:
    - name: gpu-check
      mode: job
      image: registry.dphi.space/base/pytorch:25.08-py3
      gpuRequest: true
      command:
        - python
        - -c
        - |
          import torch

          assert torch.cuda.is_available(), "CUDA is unavailable"
          print(f"CUDA device: {torch.cuda.get_device_name(0)}")
```

Submit it from the repository root in an interactive `omnicloud-cli` session:

```text
dphi> run create docs/examples/gpu-workload.yaml --idempotency-key gpu-check-001
dphi> run get YOUR_RUN_ID
dphi> run wait YOUR_RUN_ID --timeout 900
dphi> run logs YOUR_RUN_ID --component-name gpu-check
```

A successful log contains `CUDA device:` followed by the accelerator name. The
Run must reach `Succeeded`; request acceptance alone does not prove that GPU
capacity was allocated or CUDA was available.

<GpuLogs />

`gpuRequest: true` requests one shared GPU access token. It does not promise an
exclusive physical GPU. A valid run can remain `Pending` with
`GPUUnavailable`. Continue observing within your operational deadline or
cancel the run; resubmitting with another idempotency key does not create
capacity:

<RunPending />

```text
dphi> run cancel YOUR_RUN_ID
dphi> run wait YOUR_RUN_ID
```

## Benchmark compute on Thor

Measure [host elapsed time](../concepts/glossary.md) inside the workload with
a monotonic timer such as Python's `time.perf_counter()`. Start just before the
compute you want to measure and stop when that work finishes. For asynchronous
CUDA work, synchronize the device before starting the timer and again before
stopping it so the measurement includes GPU completion.

Report what the timed interval includes, such as inference for one batch or
preprocessing plus inference. Timing from CLI submission through completion
also includes scheduling and can include communication delays. Use that interval
when measuring end-to-end turnaround.
