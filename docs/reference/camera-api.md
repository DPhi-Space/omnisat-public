# Camera API reference

Workloads call the Camera API at `https://api.dphi.space/camera/api/v1` using
their [workload identity](../guides/workload-api.md). A Capture Request asks
the service to schedule imaging. Read its status to find the Delivered
product when processing completes.

| Method and path | Required scope | Input and response |
| --- | --- | --- |
| `POST /capture/create` | `camera.capture.write` | Send a supported request body and an `Idempotency-Key`. HTTP `202` returns `capture_id`, `status`, and optional `cancellation_status`. An initial status of `queued` confirms admission. |
| `GET /capture/status` | `camera.request.read` | Pass the Capture Request UUID as `capture_id`. HTTP `200` returns the request status, target, imaging, timing, delivery, deadline, and instruments. It can include a reserved `window`, a `reason_code`, and activity or cancellation details. The `assets` array contains product IDs when available. |
| `POST /capture/cancel` | `camera.capture.write` | Send a JSON object with `capture_id` and an `Idempotency-Key` header. HTTP `202` returns `capture_id`, `status`, and optional `cancellation_status`. Poll status to confirm cancellation. |
| `GET /asset/read` | `camera.product.read` | Pass the product UUID from `assets` as `product_id`. HTTP `200` returns metadata by default. Set `download=true` to receive image bytes. |

Use a fresh idempotency key for each new operation and reuse that key when
retrying the same operation. See the [imaging lifecycle](lifecycles.md#imaging)
for states and the [imaging guide](../guides/imaging.md) for a complete request.

## Supported Capture Request fields

| Field | What to send |
| --- | --- |
| `target` | Use `type: "point"` and `coordinates: [longitude, latitude]`. |
| `imaging` | For line imaging, use `resolution: "high"` with `bands: ["PAN"]`, or `resolution: "low"` with a non-empty subset of Sentinel-2 L2A bands `B01` through `B09`, `B8A`, `B11`, and `B12`. |
| `timing` | Use `kind: "asap"`. Camera-service schedules a qualifying opportunity. |
| `delivery` | Use `"offline"` and retrieve the product after delivery. |
| `deadline` | Send an object with `kind: "expire_at"`. Supply `expire_at` as an ISO 8601 mission timestamp or omit that timestamp to use mission time plus two hours. |

For **SoftSat v2**, the service sets line-imaging time to two seconds for
high-resolution PAN and three seconds per selected low-resolution band. Omit
`duration_s`. A new request that includes it, even as `null`, returns HTTP
`422` with detail `duration`. A retry using a stored key and its original
request can still return the earlier capture. When migrating, update the
script in storage or rebuild any image that sends the old field. Use a new
key for each new capture.

Low resolution requires an enabled instrument. Specify each band at most
once. For example, `"bands": ["B11", "B03", "B8A"]` requests three TIFF
planes in that order with `"resolution": "low"`. An empty list, duplicates,
unsupported bands, mixed resolutions or a disabled LOW instrument result in
HTTP `422`. Correct the request or check availability with your operator.

## Retrieve and verify a Delivered product

Read product metadata for `product_id`, `capture_id`, `footprint`, `bands`,
`byte_size`, `checksum`, `acquired_at`, `delivered_at`, and `content_type`.
Metadata also includes `object_key`, `url`, and `expires_at`. From a workload,
use `asset/read?product_id=<id>&download=true` for the bytes. Check their length
against `byte_size` and their SHA-256 against `checksum`. The delivered image
uses `image/tiff` with 16-bit samples.
