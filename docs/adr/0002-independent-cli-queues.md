# Independent CLI operation queues

The interactive CLI uses independent FIFO queues for commands, storage uplinks,
and storage downlinks. Each queue has at most one active operation, in DEV and
REALISTIC modes. Waiting for a link or completion blocks only that queue.

Operations capture their mode at submission and retain it through retries.
Transport budgets, dispatch evidence, cancellation, and progress belong to the
operation. Unknown outcomes pause the owning queue and are never replayed by
resume. Definite failures follow the configured error policy per queue.

Cross-queue dependencies are manual. Users must wait for successful completion
before submitting dependent operations. There are no barriers, file-conflict
checks, or dependency expressions. Ground remains responsible for channel
scheduling and telemetry-based availability. Refresh-token expiry policy is
unchanged.

## Verification and baseline

Queue tests cover independent workers, FIFO ordering, mixed submission modes,
scoped controls, unknown-outcome isolation, cancellation boundaries, concurrent
progress, and independent wait budgets. HTTP tests cover shared identity,
mode-specific clients, and cancellation-safe refresh. Real terminal tests cover
typing, resizing, predictions, and transfer confirmation. Ground's existing
transfer/download suite verifies telemetry accounting and independent channels.

The original dirty-worktree unit baseline was 702 passed and 9 failed. Both
queue failures are resolved: `test_switch_during_active_command_captures_next_mode`
now verifies submission-time capture, and
`test_real_session_refresh_partial_command_loss_and_new_budget` now uses the
Ground authentication endpoint and checks operation-owned state. The separately
observed `test_captured_mode_across_real_http_work[retry]` failure also passes.

Seven existing failures remain outside this queue change:

- `test_startup_password_precedes_polling_and_shell_opens_offline[dev|realistic]`
  and `test_realistic_shell_opens_without_login_and_cleans_status` retain stale
  expectations about startup authentication/password delivery.
- `test_successful_download_stays_streamed_and_refreshes_once` asserts an exact
  intermediate filesystem size that differs under the current buffering behavior.
- `test_one_shot_download_error_exits_cleanly` lacks startup credentials and
  therefore reports a password error before reaching the expected file error.
- `test_real_human_watch_resolves_console_and_restores_streams[cancel|error]`
  expects both CURRENT and STALE output, while the captured output contains STALE.

These failures were reproduced before implementation; their underlying startup,
download-buffering, and orbital-display policies were not changed to make the
suite green. Commit, push, and deployment remain separate delivery actions.

## Pilot readiness validation — 13 November 2026

The current complete CLI unit baseline is **726 passed**. The seven historical
failures above and one additional terminal prediction-layout expectation have
been resolved in test fixtures: startup now checks authenticated-session reuse
and password disposal, streaming checks bounded writes rather than a buffered
file-size coincidence, one-shot errors supply credentials, live console tests
explicitly model an interactive terminal, and prediction assertions use the
combined band/queue rows. Runtime authentication and queue policy are unchanged.

Cross-repository acceptance also covers an access token expiring while a queued
REALISTIC downlink waits for X-band, refresh with IDRS unavailable, and explicit
credential correction after refresh rejection without replaying failed work.
