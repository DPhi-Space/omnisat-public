# thor-devkit-01 supported pilot

This release is for invited customers working with DPhi support on
**thor-devkit-01**. Stable Thor is separate. Use the wheel/revision and tenant
credentials supplied during onboarding; do not substitute another deployment's
endpoint or certificate. This remains a volatile test environment: keep local
copies of input and downloaded results.

## Connect

Connect to the supplied pilot VPN/network. Install the supplied immutable CLI
wheel in a Python 3.12+ virtual environment, and install or reference the supplied
CA certificate. For this devkit the explicit endpoint is:

```bash
SSL_CERT_FILE=/path/to/devkit-01-ca.crt omnicloud-cli \
  --endpoint https://ground.dphi.space --mode realistic USERNAME TENANT
```

The operator-provided `run-devkit-01 USERNAME TENANT --mode realistic` launcher
sets this endpoint and CA. It does not change your existing CLI defaults. Enter
your password in the masked prompt; do not put it in commands, screenshots or
support logs. New accounts, tenant roles and credentials are provisioned through
pilot onboarding, not by this guide.

## Three queues and manual dependencies

Commands, uplinks and downlinks have independent FIFO queues, with at most one
active operation each. Each operation captures DEV or REALISTIC mode at submission.
The IDRS, S-band and X-band rows show their queue, wait/progress state and forecasts.
A prediction is an opportunity, not proof that a radio is usable. Capacity requires
fresh native telemetry. Changing modes affects later submissions only.

```text
storage uplink default input.bin pilot-input.bin
queue list uplink
```

Wait for that operation's successful completion before submitting the workload
that reads `/data/pilot-input.bin`. Wait for the workload to reach `Succeeded`
before downlinking its result:

```text
run create workload.yml --idempotency-key MY-UNIQUE-REQUEST-KEY
run get RUN_ID
storage downlink default pilot-result.bin ./result.bin
```

You may submit unrelated work to other queues while a transfer waits. Separate
queues do not guarantee simultaneous radio availability. Ground pointing can
interrupt IDRS, and file conflicts/dependencies are not detected automatically.
TrollSat is configured S-band only in this simulation catalogue.

## Waiting, authentication and failures

Access tokens expire normally. The existing session refreshes them when needed;
there is no automatic password login after refresh-token expiry. If credentials
are required, inspect `queue list`, then use `login` and `queue resume`.
Login uses a fresh masked prompt. If active operations prevent login, cancel only
operations the CLI identifies as safe to cancel and inspect the others first.

A failed operation is retained in history. Neither credential correction nor
resume silently resubmits it. A definite **Command not sent** failure can be
submitted again explicitly after connectivity returns. An **unknown outcome**
means remote work may have executed: its queue pauses, and you must inspect the
run/idempotency key or remote file with support before deciding what to do.
`queue resume commands` acknowledges uncertainty; it does not replay the operation.
Never treat an absent response as proof that a mutation did not happen.

```text
queue pause uplink
queue resume uplink
queue list
queue cancel OPERATION_ID
```

Pause affects new dispatch, not an operation already active. Omit the queue target
for all three queues in the selected mode. Use `--mode real|dev|all` for another
mode; `queue list` shows both modes by default. Cancellation is local and constrained by dispatch safety; it does
not undo remote work. After an explicit new submission, verify file checksums and
workload status rather than inferring success from a progress bar.

## Support and maintenance

Record the supplied release identifier, operation IDs, captured mode, wall UTC,
simulation time, station/pass and exact outcome. Do not include tokens, passwords,
transfer receipts or file contents. State whether a failure is definite or unknown.
A peer upgrade causes a short scheduled IDRS interruption; pause submissions for
the operator's maintenance window and inspect uncertain work afterward.

The pilot is monitored for peer lifecycle exceptions, DNS/authentication errors,
readiness/restarts and contact restoration. Broader self-service access and stable
promotion are separate release decisions. No credentials are included in this guide.
