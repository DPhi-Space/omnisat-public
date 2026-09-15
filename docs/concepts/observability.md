# Observability

Use run/build status and logs to observe current OmniCloud control state. Status conditions, component diagnostics, HTTP error details, and correlation IDs where supplied are the primary error surface.

Historical telemetry is eventually available and can lag the event it describes. It is appropriate for characterization, reports, and audit artifacts, not for a control decision such as whether to point an instrument or consider a capture complete. Use the owning service's current state for control.

Downlink acceptance is not delivery. Infer completion only from the downlink session's explicit `completed` state, with a bounded wait. Record an unavailable or timed-out optional telemetry/AI step as an artifact or log entry rather than claiming it confirms current state.
