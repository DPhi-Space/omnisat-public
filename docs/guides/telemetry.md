# Orbital and historical telemetry

## Current orbital state through GSM

Use `telemetry orbit` to read the latest complete simulated orbital observation.
No workload is required. All requests go through your configured GSM endpoint;
this ground-only feature remains available outside satellite contact in both
REAL and DEV modes. It does not use DEV permission to bypass onboard gates.
The GSM deployment must support orbital telemetry and have ground authentication
configured. Otherwise the CLI reports that an operator upgrade or configuration
is required.

After setup, sign in through the browser when prompted and run the following command.

```bash
./run.sh telemetry orbit
```

Inside the authenticated CLI workspace:

```text
telemetry orbit
telemetry orbit --watch
telemetry orbit --json
telemetry orbit --watch --json
```

The default command prints one snapshot. Watch waits one second between
requests, so slow responses can delay updates. Ctrl+C stops the foreground
view and returns to the prompt or exits a standalone watch successfully.
An onboard command waiting for contact does not block orbital access. Already
queued onboard work can continue while the foreground view is open.

`--json` prints one JSON object for a snapshot and one object per line during
watch. It can also precede the resource name for standalone commands.

| Value | Meaning |
| --- | --- |
| `observation.run_id` | Simulator run identity; observations from different runs are never combined. |
| `observation.simulation_time` | Source observation time, RFC 3339 UTC; this is simulation time, not workstation time. |
| `observation.frame` | Check this before comparing vectors. The earlier SGP4 profile uses TEME and SoftSat v2 uses J2000. |
| `observation.position_km` | Cartesian `x`, `y`, `z` position in km. |
| `observation.velocity_km_s` | Cartesian `x`, `y`, `z` velocity in km/s in the same frame. |
| `observation.latitude_deg`, `longitude_deg`, `altitude_km` | Ground location: angles in degrees and altitude in km. |
| `age_seconds` | Elapsed seconds since Ground received the latest complete, advancing observation. |
| `status` | `current`, `stale` or `unavailable`. |

Ground position and vectors share a source timestamp and run identity.
Mission UTC can be historical. The interactive SIM footer samples it once
a minute. It shows `SIM —` if the poll fails, reports stale or unavailable
data, or the sample is more than 65 seconds old. It can still show an earlier
sample between polls. Use watch to check freshness and compare only points
in the same run and frame.
An observation is stale immediately on feed disconnection, or after five seconds
without a newer complete observation by default. Duplicate observations do not
refresh freshness. A paused simulation can therefore show stale data even while
the stream remains connected.

Stale observations remain visible with their original simulation timestamp;
the CLI never extrapolates them. Before a complete observation exists, or after
a simulator run change until a new complete observation arrives, `observation`
is `null` and status is `unavailable`. If GSM becomes unreachable during watch,
the last displayed observation is marked stale and polling continues. Login or
authorization failures stop the command; a failed one-shot request exits with an
error. A successful stale or unavailable snapshot is still a valid response.

Public Ground reads require sign-in, a single Tenant and access to the selected
spacecraft. Customers authorized for that spacecraft see the same orbital
state. This is simulator truth for observation, not received flight telemetry,
subsystem health, an orbit prediction, or historical metrics.

## Ground stations and link observations through GSM

Use the same CLI endpoint and sign-in as `telemetry orbit`. These commands run
outside the onboard queue and work outside satellite contact. They require a
GSM deployment that supports the corresponding ground telemetry routes.

```bash
./run.sh telemetry stations --json
./run.sh telemetry links --json
./run.sh telemetry links --watch --json
```

`stations` is a snapshot only. It returns `run_id`, `status`, and `stations`. Each station has
`station_id`, `name`, `latitude_deg`, `longitude_deg`, `altitude_m`, and
`band_capabilities`. Available catalogues can be empty. An unavailable
catalogue has a null station list. A station with unknown band capabilities
has a null `band_capabilities` field and still has coordinates. When known,
capabilities are a list of entries with `band` and `direction`.

`links` returns `run_id` and three entries under `links`, named `geo_isl`,
`sband_uplink`, and `xband_downlink`. Each entry carries:

| Field | Meaning |
| --- | --- |
| `freshness` | `current`, `stale`, or `unavailable`. |
| `available` | A boolean when the evidence is current, otherwise null. |
| `observed_at`, `age_seconds` | Wall-clock receipt time in UTC and age in seconds, when known. |
| `simulation_time` | Source simulation time for a radio observation. GEO ISL has no simulation timestamp. |
| `active_station_id` | The station ID reported by fresh radio evidence, or null. |

The watch polls about once a second and emits the same JSON shape as a
snapshot. During a temporary GSM failure, retained link observations become
stale, and their availability and station IDs are cleared. Links without an
observation remain unavailable. The watch resumes on a successful read and
stops on authentication or invalid response errors. Ctrl+C ends the watch.

For a map, fetch the catalogue when the orbit or link stream reports a new run
ID. Join a fresh radio `active_station_id` to a catalogue entry only when both
responses have the same non-null `run_id`. A station's configured bands or
predicted visibility alone cannot establish that it has an active link.

## Watch orbit and links together

```bash
./run.sh telemetry watch --json
```

Use this command when an application needs both feeds. It signs in once
and polls the two existing GSM endpoints independently. Each flushed JSON
line has a `resource` field (`orbit` or `links`) and a `snapshot` field
with the same payload as the corresponding single-resource watch. The two
resources can arrive in either order. Join them by run ID as described above.
The requests have separate timeouts. In this combined watch the link request
timeout is capped at five seconds. The orbit request uses the configured
`--request-timeout` (120 seconds by default).

When a feed encounters an error outside its normal stale or unavailable
snapshot handling, the line has an `error` object with `code` and `message`
instead of a snapshot. `unavailable` is retried. `unsupported` stops polling
that resource. `signin` indicates that the session needs reauthentication.
A resource error does not block the other feed. Ctrl+C stops both feeds.

## Query historical telemetry

Call the telemetry API from a workload using the authentication pattern in
[Call OmniCloud APIs from a workload](workload-api.md).

For a complete workload, follow the
[historical telemetry example](../examples/telemetry/README.md). It queries the
historical spacecraft roll angle and recent Customer Controller logs, then saves
both responses to `/data`.

## Available query types

| Purpose | Method and path |
| --- | --- |
| Instant metric query | `GET /telemetry/api/v1/telemetry/metrics` |
| Range metric query | `GET /telemetry/api/v1/telemetry/metrics/range` |
| Instant LogQL metric expression | `GET /telemetry/api/v1/telemetry/logs` |
| Log stream over a time range | `GET /telemetry/api/v1/telemetry/logs/range` |

Prefix these paths with `https://api.dphi.space`.

## Notes

- Metric queries use PromQL.
- Log queries use LogQL.
- Metric range queries require `start`, `end`, and `step`.
- Log range queries require `start` and `end`; `step` is optional.
- Log limits range from 1 to 1000 and default to 100.
- Empty results are valid.
- Historical samples can arrive late or be duplicated.

The response is the underlying metrics or logging system's JSON response. Your
workload must handle empty results, service errors, delayed samples, and
duplicate samples.

## Time and retention

Metric and log query timestamps use the telemetry system's time axis. For
image alignment, use the image's `acquired_at` and a mission timestamp from the
same simulator run. Current orbital observations expose mission time as
`observation.simulation_time`. Historical telemetry can carry mission time
separately in an `observed_at_epsec` series. Convert the values to the same time
representation before comparing them. Historical metric names alone cannot
identify a simulation run or vector frame. Split the history at restarts and
profile changes before comparing vectors. See
[Image timestamps](imaging.md#image-timestamps).

Metrics are currently retained for 15 days. Log retention is not defined by
this documentation, and logs can be lost before collection during runtime
rotation or node loss. Store important reports in `/data` and retrieve them.

## Who can see what

- A workload with `telemetry.read` can query public measurements within its
  Tenant and the shared spacecraft measurements published for customers.
  SoftSat v2 exposes navigation, attitude (including roll in degrees), timing
  and validity. Workload log queries are limited to the workload's Tenant.
  The legacy snapshot endpoint requires administrator access.
- Ground shows link observations in the CLI. The Ground dashboard can also
  show satellite mode and illumination where enabled. Viewing it requires
  dashboard and spacecraft access. A mode such as station tracking identifies
  what the spacecraft is doing without identifying a customer or target.
- The CLI's REAL and DEV modes select the communication path. Neither setting
  grants access to engineering data or changes the satellite's operating mode.

## Predicted ground visibility

When enabled for your environment, the interactive CLI shows the next S-band and
X-band visibility windows beside their queues in **simulation time (UTC)**.
Predictions refresh automatically after sign-in, including while operations wait for
connectivity or transfer capacity. Forecast requests reuse the session token-refresh
handler. Unavailable forecasts show a reason beside the band queue.
On the v2 radio profile, Ground uses current orbit observations and the active
station catalogue. Visibility estimates remain available without GEO contact while
observations stay fresh. Earlier pilot deployments can use cached forecasts
or refresh them through the onboard Orbit Service.
A missing or expired forecast shows an unavailable indicator. Narrow terminals
shorten the details.

On the SBand and XBand rows, `●` means inside a predicted window, `○` means
outside a window or no predicted pass, and `◌` means no usable forecast.
Use `telemetry links` for observed availability. A predicted window means
the spacecraft is geometrically visible from a ground station. A radio may
still lack power, be pointed elsewhere or be busy. Both bands can share the
same visibility window.
Earlier requests in each queue may use the available capacity. On v2, a large
S upload may span several visits to the same station. X requires a complete
reception in a single attempt.
The displayed window is therefore **not a transfer-completion estimate**.
