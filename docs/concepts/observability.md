# Observe work and diagnose problems

Every accepted run and build receives an identifier. Keep that identifier until
you have collected the result: it connects status, logs, cancellation, and
support evidence.

Use status for the platform's current understanding of a resource:

```text
dphi> run get YOUR_RUN_ID
dphi> build get YOUR_BUILD_ID
```

Use logs to understand what a program or builder reported:

The [run status](../reference/cli-output.md#run-status) and
[successful build](../reference/cli-output.md#published-build) examples show the
status formats. Compare [program logs](../reference/cli-output.md#program-logs)
with [builder logs](../reference/cli-output.md#builder-logs) for their output.

```text
dphi> run logs YOUR_RUN_ID
dphi> run logs YOUR_RUN_ID --component-name worker
dphi> build logs YOUR_BUILD_ID
```

Status conditions and component diagnostics can include a reason, message,
suggested remediation, and exit code. Preserve these fields, the resource ID,
and any correlation ID when contacting support.

## Current state and historical telemetry

Historical telemetry is retained measurement and log data. It can arrive late
or contain duplicate samples, and it does not represent authoritative current
spacecraft state. Use it for analysis, reports, and audits, never as the source
for a live control decision.

Likewise, request acceptance is not completion. A Run ID means a run was
accepted, and a downlink session marked `completed` currently represents
inferred service tracking rather than proof of physical delivery.
