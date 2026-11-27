---
slug: /examples/ai
---

# LLM workload examples

These examples call hosted LLMs from a workload. Confirm that your tenant has
LLM inference access before submitting a run.

| Example | Status | Purpose |
| --- | --- | --- |
| `vllm-chat.yaml` | Validated on Thor Stable in DEV | Authenticate with the injected machine identity, list models, and send one chat request. |
| `vllm-burst.yaml` | Approval required | Make five concurrent requests for capacity testing. |

Submit the single-request example:

```text
dphi> run create docs/examples/llm/vllm-chat.yaml --idempotency-key llm-workload-001
dphi> run wait YOUR_RUN_ID --timeout 900
dphi> run logs YOUR_RUN_ID --component-name vllm-chat
```

The job logs the available model IDs and the completion response. By default it
uses the first model in the catalog. To select a different model, set
`VLLM_MODEL` in the workload environment to an ID from the catalog.
The [HTTP API reference](../../reference/http-api.md) lists the model routes.

Run the burst example only with platform approval. It deliberately creates
concurrent inference load.
