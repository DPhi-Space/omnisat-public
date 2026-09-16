# AI workload examples

These examples call an AI model from inside a workload using the injected
machine identity. Confirm the model name with `cc-cli> ai models` before running
them, and update the `model` field if necessary. Ask the platform operator to
confirm that your tenant has AI inference access.

| Example | Status | Purpose |
| --- | --- | --- |
| `vllm-chat.yaml` | Workload validation pending | Makes one deterministic chat request. |
| `vllm-burst.yaml` | Approval required | Makes five concurrent requests for capacity testing. |

Submit the single-request example:

```text
cc-cli> run create docs/examples/ai/vllm-chat.yaml --idempotency-key ai-workload-001
cc-cli> run wait YOUR_RUN_ID --timeout 900
cc-cli> run logs YOUR_RUN_ID --component-name vllm-chat
```

Do not run the burst example without platform approval. It deliberately creates
concurrent inference load.
