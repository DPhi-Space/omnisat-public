# Troubleshooting

import RunFailed from '../_partials/cli-output/_run-failed.md';
import QueueModeRefusal from '../_partials/cli-output/_queue-mode-refusal.md';

| Symptom | What to do |
| --- | --- |
| DNS failure before sign-in | Check that your network can resolve `login.public.dphispace.com` and `ground.public.dphispace.com`. |
| TLS failure before sign-in | Check your system clock and HTTPS trust store, then restart `omnicloud-cli`. |
| `401` | Rerun the command and approve device sign-in if the saved session expired. In the shell, use `login` and resume the affected queue. |
| `403` | The feature is not enabled for your tenant. Preserve the response and contact support. |
| `409` on an accepting request | Reuse the original idempotency key for the original intent. A key cannot represent changed intent. |
| `Pending` with `GPUUnavailable` | Capacity is temporarily unavailable. Observe, wait with a bounded timeout, or cancel; changing a retry key does not reserve a GPU. |
| `Completing` run | Wait for finite endpoint cleanup; it is not terminal yet. |
| Downlink accepted but no result | Poll the individual session with a bounded deadline. Sessions are lost on restart, and completion is not delivery proof. |
| Lost Run ID | Use [Recover a Run ID](workloads.md#recover-a-run-id) to find it on the same spacecraft and Tenant. |
| A workload failed | Use `run get` for conditions and component diagnostics, then `run logs` with a component filter. Preserve the Run ID and correlation ID for support. |

For an uncertain create response, first repeat the exact request with the same
idempotency key. Creating a new key can create independent work. Terminal run
records are retained for seven days, so collect evidence promptly.

After a platform CA rotation, install the replacement root before cutover and
keep the previous root until OmniCloud confirms it can be removed. Restart
`omnicloud-cli` after refreshing the trust store.
