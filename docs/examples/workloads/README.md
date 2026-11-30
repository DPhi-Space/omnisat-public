# Workload behavior examples

Use the rendered [run status](../../reference/cli-output.md#run-status),
[failed diagnostics](../../reference/cli-output.md#failed-component-diagnostics),
[program logs](../../reference/cli-output.md#program-logs), and
[cancellation](../../reference/cli-output.md#cancellation-acceptance) examples
to interpret the commands below.

These manifests demonstrate specific workload behaviors. They are reference
and diagnostic examples, not the recommended first-run path.

| Directory | Contents |
| --- | --- |
| `basic/` | Jobs, tenant-local services, and shared storage. |
| `diagnostics/` | Expected failures, denied image pulls, and egress policy checks. |
| `integrations/` | LLM, camera, and telemetry API checks from a workload. |
| `lifecycle/` | Temporary job endpoints, endpoint reuse, and log pagination. |
| [`storage/`](storage/README.md) | Named read-write mounts shared across components, with lifecycle and safe deletion. |

Read each manifest's header before submitting it. Some examples are expected to
fail, some require a single-tenant OmniCloud test environment, and service examples run until you
cancel them. The integration examples require the corresponding LLM inference,
historical telemetry, or imaging access for your tenant. Use a distinct
idempotency key for every intentional run:

```text
dphi> run create MANIFEST_PATH --idempotency-key UNIQUE_KEY
dphi> run get YOUR_RUN_ID
dphi> run logs YOUR_RUN_ID --component-name COMPONENT_NAME
dphi> run wait YOUR_RUN_ID --timeout 900
```

## Inspect a failed job alongside a running service

Copy [`diagnostics/fails.yaml`](diagnostics/fails.yaml) to a local manifest named
`mixed-failure.yaml`. Set both `DIAGNOSTIC_DIR` values to the same unused
directory under `/data`, such as `/data/examples/workload-diagnostics/<unique-id>`.
Submit with a fresh idempotency key:

```text
dphi> run create mixed-failure.yaml --idempotency-key YOUR_UNIQUE_KEY
dphi> run get YOUR_RUN_ID
```

Use the returned Run ID and repeat `run get` until the `fail` job shows `Failed`
with exit code `13`. The Run can show `Running` with `FailuresPresent=True`
while its `service` component stays active. `run wait` observes the Run and
can time out while the service is still running.

After recording the component diagnostics, stop the Run and verify cleanup:

```text
dphi> run cancel YOUR_RUN_ID
dphi> run wait YOUR_RUN_ID
dphi> run get YOUR_RUN_ID
```

A cancellation receipt confirms acceptance. Verify the terminal phase is
`Canceled`. In a one-shot command, `run wait` exits `1` for this terminal phase.

To see a finite-only failure, remove the `service` component and choose another
unused `DIAGNOSTIC_DIR` and idempotency key. In this variant, `ping` and `pong`
succeed, `fail` exits `13`, and the Run reaches `Failed`.

## Check workload egress

[`diagnostics/egress-policy.yaml`](diagnostics/egress-policy.yaml) reports two
independent HTTPS results. An HTTP response from the OmniCloud gateway proves
reachability, including a `401` that indicates authorization is required. The
external probe always runs. If it receives no HTTP response, its curl error
helps distinguish a DNS, connection, or TLS failure from an explicit denial.

The probe job exits `0` when the gateway responds and the external destination
returns no HTTP response within its timeout. It exits `1` otherwise. The result
describes those two requests from that workload.
