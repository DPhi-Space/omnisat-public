# Troubleshooting

| Symptom | What to do |
| --- | --- |
| DNS or TLS failure before sign-in | Check public DNS, outbound HTTPS, and the system trust store. Do not add private host mappings. |
| `401` after a long operation | The client refreshes once where supported. Sign in again if refresh fails. |
| `403` from AI or telemetry | Confirm the tenant has `ai.inference.invoke` or optional `telemetry.read`; customers request changes through OmniCloud. |
| `409` on an accepting request | Reuse the original idempotency key for the original intent. A key cannot represent changed intent. |
| `Pending` with `GPUUnavailable` | Capacity is temporarily unavailable. Observe, wait with a bounded timeout, or cancel; changing a retry key does not reserve a GPU. |
| `Completing` run | Wait for finite endpoint cleanup; it is not terminal yet. |
| Downlink accepted but no artifact | Poll the session's completion state. Acceptance alone does not establish delivery. |
| A workload failed | Use `run get` for conditions and component diagnostics, then `run logs` with a component filter. Preserve the Run ID and correlation ID for support. |

For an uncertain create response, first repeat the exact request with the same idempotency key. Creating a new key can create independent work. Terminal run history is retained for 7 days under current Platform policy, so collect evidence promptly.
