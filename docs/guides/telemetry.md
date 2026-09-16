# Query historical telemetry

**Pilot status: experimental.** Historical telemetry is suitable for analysis
and reporting. It is not an authoritative source of current spacecraft state
and must never drive a control decision.

Call the telemetry API from a workload using the authentication pattern in
[Call OmniCloud APIs from a workload](workload-api.md).

For a complete workload, follow the
[historical telemetry example](../examples/telemetry/README.md). It queries the
historical battery percentage and recent Customer Controller logs, then saves
both responses to `/data`.

## Available query types

| Purpose | Method and path |
| --- | --- |
| Legacy recent snapshot | `GET /telemetry/api/v1/telemetry/snapshot` |
| Instant metric query | `GET /telemetry/api/v1/telemetry/metrics` |
| Range metric query | `GET /telemetry/api/v1/telemetry/metrics/range` |
| Instant LogQL metric expression | `GET /telemetry/api/v1/telemetry/logs` |
| Log stream over a time range | `GET /telemetry/api/v1/telemetry/logs/range` |

Prefix these paths with `https://api.dphi.space`.

## Notes

- Metric queries use PromQL.
- Log queries use LogQL.
- OmniCloud adds the permitted tenant scope to each query. Do not include a
  `user_type` matcher yourself.
- Metric range queries require `start`, `end`, and `step`.
- Log range queries require `start` and `end`; `step` is optional.
- Raw log-stream selectors such as `{service="customer-controller"}` must use
  the range endpoint. Loki does not accept them as instant queries.
- Log limits range from 1 to 1000 and default to 100.
- Empty results are valid.
- Historical samples can arrive late or be duplicated.

The response is the underlying metrics or logging system's JSON response. Your
workload must handle empty results, service errors, delayed samples, and
duplicate samples.

## Time and retention

Metric and log query timestamps use the telemetry system's time axis. Mission
time can be provided separately in an `observed_at_epsec` series. Do not assume
those clocks are interchangeable.

Metrics are currently retained for 15 days. Log retention is not defined by
this documentation, and logs can be lost before collection during runtime
rotation or node loss. Store important reports in `/data` and retrieve them.

The snapshot endpoint is a lossy legacy reconstruction with a short lookback.
It can omit stale values and cannot reconstruct arbitrary strings. Prefer
purpose-built service status endpoints for current operation state.
