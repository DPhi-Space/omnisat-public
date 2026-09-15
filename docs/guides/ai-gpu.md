# AI And GPU

AI inference requires `ai.inference.invoke`, the default OmniCloud AI entitlement. Verify the live model catalog before selecting a model:

```bash
cc-cli <user> <tenant> ai models
cc-cli <user> <tenant> ai chat "Summarize these observations"
```

The CLI uses the OpenAI-compatible inference route at `https://api.dphi.space/vllm/v1`. AI output is a service response, not workload completion evidence.

Set `gpuRequest` to a positive integer in a component specification only when the workload needs GPU capacity. It is scheduler-visible intent, not a reservation or guarantee of immediate execution. A valid run can remain `Pending` with `GPUUnavailable` while suitable capacity is unavailable. Keep polling status or use a sufficiently long bounded `run wait`; cancel when the work is no longer useful.

The [GPU/AI placeholder](../examples/gpu-ai.md) is intentionally a starting point, not a promise of a particular accelerator, model, or capacity level.
