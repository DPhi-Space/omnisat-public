# Troubleshooting

import RunFailed from '../_partials/cli-output/_run-failed.md';
import QueueModeRefusal from '../_partials/cli-output/_queue-mode-refusal.md';

| Symptom | What to do |
| --- | --- |
| DNS failure before sign-in | Confirm that you are using the pilot network path supplied during onboarding. VPN details are still being finalized; do not invent a host mapping. |
| TLS failure before sign-in | Verify the [platform CA](../getting-started.md#install-the-platform-ca), refresh the trust store, and restart `omnicloud-cli`. Do not use `--insecure` for normal access. |
| `401` | Sign in again. Controller and storage requests can refresh once; AI requests currently do not. |
| `403` | The feature is not enabled for your tenant. Preserve the response and contact support. |
| `409` on an accepting request | Reuse the original idempotency key for the original intent. A key cannot represent changed intent. |
| `Pending` with `GPUUnavailable` | Capacity is temporarily unavailable. Observe, wait with a bounded timeout, or cancel; changing a retry key does not reserve a GPU. |
| `Completing` run | Wait for finite endpoint cleanup; it is not terminal yet. |
| Downlink accepted but no result | Poll the individual session with a bounded deadline. Sessions are lost on restart, and completion is not delivery proof. |
| A workload failed | Use `run get` for conditions and component diagnostics, then `run logs` with a component filter. Preserve the Run ID and correlation ID for support. |

For an uncertain create response, first repeat the exact request with the same
idempotency key. Creating a new key can create independent work. Terminal run
records are retained for seven days, so collect evidence promptly.

After a platform CA rotation, install the replacement root before cutover and
keep the previous root until OmniCloud confirms it can be removed. Restart
`omnicloud-cli` after refreshing the trust store.
