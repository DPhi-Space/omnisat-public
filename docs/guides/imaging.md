# Use the imaging capability

Submit Capture Requests from a workload, poll until a product is delivered, then
download the image bytes. Camera-service owns admission and scheduling. Orbit
predictions only help choose which target to ask for first; they do not guarantee
capture. No callback endpoint is required.

Requests share spacecraft pointing with communications. See
[Space environment and simulation](../concepts/space-environment.md#shared-pointing-and-scheduling).

## Call sequence

Base path: `https://api.dphi.space/camera/api/v1`.

| Step | Call |
| --- | --- |
| 1 | `POST /capture/create` with `Idempotency-Key` → `202` with `capture_id` and current `status`. The request may already be `committed`. |
| 2 | Poll `GET /capture/status?capture_id=…` until `delivered` (or a terminal status) |
| 3 | `GET /asset/read?product_id=…` for metadata |
| 4 | `GET /asset/read?product_id=…&download=true` for image bytes |

Request cancellation early with `POST /capture/cancel`. A capture can still
show `committed` after preparation has started, when cancellation can be
refused. Poll status to confirm the outcome. Status meanings are in [Imaging lifecycle](../reference/lifecycles.md#imaging).

## Request body (supported profile)

```json
{
  "target": { "type": "point", "coordinates": [12.5, 41.9] },
  "imaging": { "resolution": "high", "bands": ["PAN"] },
  "timing": { "kind": "asap" },
  "delivery": "offline",
  "deadline": { "kind": "expire_at" }
}
```

See the [Camera API reference](../reference/camera-api.md) for supported fields,
authentication scopes, and admission errors.

Status responses may still echo unused schema fields as `null`; ignore them.

## What to expect

**Lifecycle.** Each `capture_id` moves independently through
`queued → committed → executing → processing → delivered` (or a terminal
failure). Several requests can be outstanding together. Each needs its own
pointing window. Plan for one scan at a time, including when mixing PAN and
LOW. A job processing an earlier image can run during a later scan if compute
capacity is available.

**Reserved window.** After commit, status includes `window.start` / `window.end`.
The SoftSat v2 profile specifies two seconds of imaging for PAN and three
seconds **per requested band** for LOW where enabled. The scheduler reserves
165 mission seconds before each scan for pointing and command dispatch.
Submit early. Preparation can begin before the target becomes visible, and
even nearby targets need separate reservations. Readout and processing take
extra time after the scan.

**Product format.** The SoftSat v2 profile delivers unsigned 16-bit TIFF
samples (`image/tiff`). PAN stores 12-bit values in a single plane of 9,434
lines × 8,256 columns. LOW stores 2,100 lines × 1,940 columns per requested
band, in request order. You can request any valid subset. The full 12-band profile
has been exercised with simulated scenes. Plan separate
requests for PAN and LOW.

**Verification.** Compare downloaded byte length and SHA-256 to the metadata
before keeping the file. A featureless frame over the ocean can still be a valid product.
If a request fails, inspect its status and `reason_code`. A new acquisition
needs a new key. If you lost the submission response, retry the same request
with its original key first.

## Image timestamps

- `acquired_at` records when the image was captured in mission time.
- `delivered_at` records when the product was catalogued for delivery in wall-clock time.

Status deadlines and reserved windows also use mission time. To align an image
with telemetry, use `acquired_at` and telemetry mission timestamps from the same
simulator run. See [Time and retention](telemetry.md#time-and-retention) for the
time fields available in orbital observations and historical telemetry.

## Simulated image data

Geographic imagery is derived from **Sentinel-2 L2A** scenes. Treat the
products as engineering imagery and keep these limitations in mind.

- When the requested footprint spans more than one Sentinel tile, these are stitched together.
  Adjacent tiles can be from different acquisition times, so a single product is **not guaranteed to be
  temporally consistent**.
- Delivered products are **not georeferenced and orthorectified onto a UTM grid**. They follow the
  instrument pushbroom geometry. The `footprint` metadata can be empty.
  The requested point and nominal swath alone cannot establish the area
  covered by each band or the position of a feature in the image.
- High-resolution detail is produced by a **super-resolution model** applied to
  Sentinel-2 data, then resampled to the commanded scene. It is **not**
  measured high resolution imagery and must **not** be treated as scientifically proven
  or scientifically valid data.
- LOW bands with different native resolutions are resampled to a common
  10 m grid. The table gives approximate sampling at nadir. Actual ground
  coverage varies with viewing angle and range.

| Resolution | Bands | GSD | Pixels per line | Across-track swath |
| --- | --- | --- | --- | --- |
| `high` | Panchromatic (`PAN`) | 1.64 m | 8,256 | 13.5 km |
| `low` | Sentinel-2 L2A (`B01`, `B02`, `B03`, `B04`, `B05`, `B06`, `B07`, `B08`, `B09`, `B8A`, `B11`, and `B12`) | 10 m | 1,940 | 19.4 km |

## Examples

The [imaging example](../examples/imaging/README.md) selects a target, waits for
delivery, and stores the verified product under `/data/results/imaging`.
Retrieve with `storage downlink`. Use an operator-approved OmniCloud test environment and keep
independent copies.
