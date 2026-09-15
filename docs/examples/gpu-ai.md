# GPU And AI Placeholder

`ai.inference.invoke` is included by default for customer tenants. Contact the Platform team if inference is unavailable for your tenant. Requesting a GPU does not reserve one; a run can stay pending while matching capacity is unavailable.

```yaml
spec:
  components:
    - name: gpu-ai-placeholder
      mode: job
      # Replace with an image reference approved for your tenant by the Platform team.
      image: <platform-approved-image>
      gpuRequest: 1
      command: ["sh", "-c", "run your GPU or AI workload"]
```

Submit with an idempotency key and observe it with `run get` or `run wait`. If status reports `GPUUnavailable`, wait within your operational deadline or cancel; do not infer that acceptance means capacity was allocated.
