# Advanced GPU examples

Start with the one-GPU example in the
[GPU guide](../../guides/ai-gpu.md#request-gpu-capacity). The examples here are
for controlled capacity and integration tests.

The camera integration also needs AI inference access and is restricted to an
approved single-tenant imaging environment.

| Example | Status | Purpose |
| --- | --- | --- |
| `cuda-multi.yaml` | Approval required | Starts four concurrent one-GPU jobs. |
| `cuda-burst.yaml` | Approval required | Starts ten short one-GPU jobs. |
| `cuda-service.yaml` | Validation pending | Starts a long-running service with one GPU. |
| `vllm-camera.yaml` | Single-tenant experimental | Checks one GPU, AI inference, and camera command acceptance. |

Capacity tests can remain `Pending` when the cluster has fewer free GPUs than
requested. Do not resubmit them with new idempotency keys. Cancel long-running
services after collecting their logs:

```text
cc-cli> run cancel YOUR_RUN_ID
cc-cli> run wait YOUR_RUN_ID
```

For `vllm-camera.yaml`, upload the script first:

```text
cc-cli> storage uplink default docs/examples/gpu/gpu-vllm-camera.py examples/gpu-vllm-camera.py
cc-cli> run create docs/examples/gpu/vllm-camera.yaml --idempotency-key gpu-vllm-camera-001
```
