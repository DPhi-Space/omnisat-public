# AI workload examples

The CLI's [model catalog](../../reference/cli-output.md#ai-model-catalog) and
[chat result](../../reference/cli-output.md#ai-response) examples show the
inference response formats. Workload execution uses the usual
[acceptance](../../reference/cli-output.md#run-acceptance),
[wait result](../../reference/cli-output.md#wait-result), and
[log wrapper](../../reference/cli-output.md#program-logs); the program's own log
contents depend on its model response.

These examples call an AI model from inside a workload using the injected
machine identity. Confirm the model name with `dphi> ai models` before running
them, and update the `model` field if necessary. Ask the platform operator to
confirm that your tenant has AI inference access.

| Example | Status | Purpose |
| --- | --- | --- |
| `vllm-chat.yaml` | Workload validation pending | Makes one deterministic chat request. |
| `vllm-burst.yaml` | Approval required | Makes five concurrent requests for capacity testing. |

Submit the single-request example:

```text
dphi> run create docs/examples/ai/vllm-chat.yaml --idempotency-key ai-workload-001
dphi> run wait YOUR_RUN_ID --timeout 900
dphi> run logs YOUR_RUN_ID --component-name vllm-chat
```

Do not run the burst example without platform approval. It deliberately creates
concurrent inference load.
