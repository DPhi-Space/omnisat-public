# Full-pipeline imaging CONOPS

This advanced example runs a complete imaging concept of operations (CONOPS) as
one job in your tenant. It requests a capture, processes the image on a GPU,
records the spacecraft telemetry, creates an AI report, and submits the results
for downlink.

:::warning Single-tenant experiment
Run this example only on an approved single-tenant flatsat. Before starting,
ask the platform operator to confirm that:

- your tenant has `camera.capture.write`, `camera.request.read`,
  `camera.product.read`, `orbit.passes.read`, `telemetry.read`, and
  `ai.inference.invoke`, plus
  `downlink.message.create` if phase 7 should downlink;
- the flatsat camera returns frames with scene content (see
  [The capture needs scene content](#the-capture-needs-scene-content)); and
- relay downlink is available for this test, if phase 7 should downlink.

Downlink sessions are not durable or tenant-isolated, and `completed` does not
prove that a specific file reached its destination. Keep the results in tenant
storage even when downlink reports success.
:::

Everything you need is in `docs/examples/conops-imaging/`:

| File | Purpose |
| --- | --- |
| `conops_imaging.py` | Runs the workflow. |
| `Dockerfile` | Builds the application on the OmniCloud PyTorch base image. |
| `image-build.yaml` | Describes how to build the container image. |
| `workload.yaml` | Describes the GPU job. Replace `tenant-a` before submitting it. |
| `mobile_sam.pt` | MobileSAM model weights, downloaded separately before the build. |

Run the commands from the `omnisat-public` repository root so the
`docs/examples/conops-imaging/...` paths below resolve.

The job has eight phases:

| Phase | What happens |
| --- | --- |
| 0 `plan` | Ask orbit-service when each catalog target next passes, then request a capture of the soonest one that camera-service accepts. |
| 1 `commit` | Wait for the capture to be committed to a pass window. |
| 2 `capture` | Wait for the exposure and for camera-service to deliver the product. |
| 3 `fetch` | Download the product and verify its size and checksum. |
| 4 `segment` | Use MobileSAM on the GPU to segment the image. |
| 5 `characterise` | Query historical telemetry to describe the spacecraft during the pass. |
| 6 `analyse` | Ask the platform AI service to write a short observation report. |
| 7 `downlink` | Submit the segmentation, report, and pass record for downlink and monitor each transfer. Skipped, with the reason, when downlink-service answers `403`. |

camera-service chooses the pass. It searches up to two hours of mission time
ahead and refuses a target it cannot image in that time, so you can submit the
job at any time. See [How phase 0 chooses a target](#how-phase-0-chooses-a-target).

Every wait has a deadline. If a deadline expires, the final log says what the
job was waiting for and what camera-service last reported. If the job gives up
before the product is delivered, it cancels the capture request.

The weights are not committed. Download the MobileSAM weights pinned to upstream
commit `f706ad9c4eb7f219c00d9050e46328518ffb65d2`, then verify the file before
uplinking the build context. MobileSAM is distributed under the Apache-2.0
license; review its upstream license before sharing it.

```bash
curl --fail --location \
  --output ./docs/examples/conops-imaging/mobile_sam.pt \
  https://raw.githubusercontent.com/ChaoningZhang/MobileSAM/f706ad9c4eb7f219c00d9050e46328518ffb65d2/weights/mobile_sam.pt
printf '%s  %s\n' \
  6dbb90523a35330fedd7f1d3dfc66f995213d81b29a5ca8108dbcdd4e37d6c2f \
  ./docs/examples/conops-imaging/mobile_sam.pt | sha256sum --check
```

## 1. Upload the build files

The image builder receives only the stored `conops-imaging/` directory, not the
other files in your tenant volume. Upload the Dockerfile to the volume root and
the application files to that directory:

```text
cc-cli> storage uplink default docs/examples/conops-imaging/Dockerfile Dockerfile.conops-imaging
cc-cli> storage uplink default docs/examples/conops-imaging/conops_imaging.py conops-imaging/conops_imaging.py
cc-cli> storage uplink default docs/examples/conops-imaging/mobile_sam.pt conops-imaging/mobile_sam.pt
cc-cli> storage files default conops-imaging
```

The target catalog is already included in `conops_imaging.py`, so these are the
only three files you need to upload.

## 2. Build the image

The build installs `ultralytics` from OmniCloud's approved Python package
mirror. Do not add credentials, public package indexes, or other secrets to the
build arguments.

The Dockerfile installs the MobileSAM dependencies in `/opt/conops-venv` and
reuses the PyTorch and CUDA packages already provided by the base image. This
prevents `pip` from replacing the platform's GPU-enabled PyTorch with a generic
build that might not support the GPU. The Dockerfile also checks the PyTorch and
NumPy installation during the build, so an incompatible image fails before you
submit a workload.

```text
cc-cli> build create docs/examples/conops-imaging/image-build.yaml --idempotency-key conops-imaging-v2
cc-cli> build wait YOUR_BUILD_ID --timeout 3600
cc-cli> build logs YOUR_BUILD_ID
```

## 3. Run it

Edit these two values in `workload.yaml` before submitting it:

| Setting | Example value | What to change |
| --- | --- | --- |
| Workload image | `registry.dphi.space/tenant-a/conops/imaging:v2` | Replace `tenant-a` with your Tenant ID. Keep the tag equal to the tag in `image-build.yaml`. |
| Downlink callback | `https://example.invalid/replace-with-public-downlink-webhook` | Replace the whole value with a public HTTPS webhook that the satellite's on-board computer (OBC) can reach. |

### Connections

```mermaid
flowchart TD
    job["conops-driver job<br/>GPU"]
    gateway["OmniCloud gateway"]
    camera["Camera service"]
    orbit["Orbit service"]
    telemetry["Telemetry service"]
    ai["AI inference"]
    downlink["Downlink service"]
    storage["Tenant storage"]
    obc["Satellite OBC"]
    webhook["Public HTTPS webhook"]

    job -->|"search target passes"| gateway
    gateway --> orbit
    job -->|"query pass telemetry"| gateway
    gateway --> telemetry
    job -->|"request capture, poll status,<br/>download product"| gateway
    gateway --> camera
    job -->|"request report"| gateway
    gateway --> ai
    job -->|"submit files and poll status"| gateway
    gateway --> downlink
    job -->|"save results"| storage
    downlink -->|"send artifacts"| obc
    obc -.->|"delivery callback"| webhook
```

The job only makes outgoing requests. The downlink callback is sent by the
satellite OBC from outside OmniCloud, so it must use a public HTTPS address. The
job does not rely on that callback; it checks each downlink session through the
API instead.

```text
cc-cli> run create docs/examples/conops-imaging/workload.yaml --idempotency-key conops-imaging-run-v1
cc-cli> run logs YOUR_RUN_ID --component-name conops-driver
cc-cli> run wait YOUR_RUN_ID --timeout 86400
```

While phases 1 and 2 run, the flatsat Grafana dashboard shows the spacecraft
turning toward the target. The `3DSat`, `Yaw-Pitch-Roll`, pointing-error, and
target visibility panels show the same activity reported in the job logs.

### Optional settings

You can add these environment variables to the `conops-driver` component:

| Variable | Purpose |
| --- | --- |
| `TARGET_NAME`, `TARGET_LAT`, `TARGET_LON` | Use one target instead of choosing from the catalog. Set both coordinates together. |
| `ACCESS_HORIZON_SECONDS` | Set how far ahead, in mission time, the capture may be scheduled. camera-service never searches more than two hours ahead. |
| `MIN_WINDOW_SECONDS` | Set the capture duration, which is also the shortest pass window camera-service accepts. |
| `POLL_SECONDS` | Set how often the job checks capture and downlink status. |
| `WAIT_SLACK`, `WAIT_MARGIN_SECONDS` | Increase the delivery deadline when mission time is running slowly. |
| `PASS_STEP_SECONDS`, `PASS_MAX_POINTS` | Control the resolution and maximum size of the telemetry query. |
| `PASS_QUERY_SLACK_SECONDS` | Include telemetry from shortly after the product is delivered. |
| `PASS_RELAY_DEADLINE_SECONDS` | Set how long phase 5 waits for delayed telemetry. |
| `VLLM_URL`, `VLLM_MODEL` | Select the AI endpoint and text model used for the report. |
| `DOWNLINK_DEADLINE_SECONDS` | Set the maximum wait for each downlink session. |

## 4. Retrieve the result

```text
cc-cli> storage files default conops-imaging-run
cc-cli> storage downlink default conops-imaging-run/YOUR_IMAGE_NAME.png ./capture.png
cc-cli> storage downlink default conops-imaging-run/YOUR_IMAGE_NAME-segmented.png ./segmented.png
cc-cli> storage downlink default conops-imaging-run/YOUR_IMAGE_NAME-report.txt ./report.txt
cc-cli> storage downlink default conops-imaging-run/YOUR_IMAGE_NAME-pass.json ./pass.json
```

The job always writes `<image-name>-pass.json` to tenant storage. If telemetry
was unavailable, the file explains why and the job does not submit that file for
downlink.

## Before you rerun it

After every source change, choose a new `image.tag` in `image-build.yaml` and use
the same tag in `workload.yaml`. Workers cache images by tag, so reusing a tag
can silently run an older build. Use a new idempotency key for every run:

```text
cc-cli> run create docs/examples/conops-imaging/workload.yaml --idempotency-key conops-imaging-run-v2
```

## How phase 0 chooses a target

The job asks orbit-service for the first pass over every catalog target, with
one request:

```text
POST /orbit/api/v1/passes/search
{"targets": [{"id": "Rome", "latitude_deg": 41.9028, "longitude_deg": 12.4964}, ...],
 "min_elevation_deg": 57, "limit_per_target": 1}
```

orbit-service searches the next 24 hours from the current mission time. An
elevation of 57 degrees is the MultiScape200's 30-degree off-nadir limit seen
from the target at the spacecraft's altitude. A request carries at most 100
targets, so a larger catalog is searched in several requests.

The job then requests a capture of each target, soonest pass first, until
camera-service accepts one. A target with no pass in the next 24 hours is
requested last. camera-service answers `422 no_qualifying_pass` or
`422 unsatisfiable_geometry` for a target it cannot image within the horizon, and
the job moves on to the next. Any other refusal, such as `admission_closed` or
`observation_stale`, stops the job because it would refuse every target.

orbit-service only decides the order of the requests. camera-service computes
the pass itself, so a wrong or missing prediction costs a few refused requests,
never a wrong capture. If orbit-service is unavailable, or the tenant lacks
`orbit.passes.read`, the job requests the catalog in its listed order and
camera-service applies its default two-hour deadline.

When the capture is committed, the job logs the committed window next to the
predicted pass start, so you can compare the two.

## How the telemetry phase works

Phase 5 makes one historical query for the period between the capture request
and one minute after the product is delivered:

```text
GET /telemetry/api/v1/telemetry/metrics/range
    ?query=telemetry_value{name=~"obc\\.satellite\\.pointing\\.final_target_error_deg|..."}
    &start=<wall epoch>&end=<wall epoch>&step=5s
```

The response describes the spacecraft during the pass, including pointing
error, body rate, wheel saturation, battery use, camera power and temperature,
and ground position. The job stores the full series and gives a short summary to
the AI model. The summary leaves pointing error out: it spikes to tens of
degrees around the exposure, so neither its value at capture nor its peak
describes how well the target was held. The full series is still in the pass
record.

### Why phase 5 may wait

Telemetry can arrive several seconds after the product is delivered. A query
made immediately can return HTTP `200` with valid but incomplete data. The job
repeats the query until samples cover the requested period. If the data does not
catch up before `PASS_RELAY_DEADLINE_SECONDS`, the job saves the partial
telemetry instead of discarding it.

### Mission time and wall time

camera-service plans and reports the committed window in mission time, which
the simulator may run faster than real time. The telemetry database uses
wall-clock timestamps from when each sample was stored. Phase 5 therefore uses
`time.time()` values recorded when the capture was requested, when it was first
seen executing, and when it was delivered. Using a mission timestamp could
return HTTP `200` with no samples, so the job treats an empty result as missing
telemetry rather than as a series of zeroes.

Historical telemetry is for describing a completed pass, never for controlling
the spacecraft. If telemetry returns `403`, `503`, or another error, the job
records the reason in `<image-name>-pass.json` and continues. AI analysis follows the same rule: a failed report does not discard
an image that was already captured.

## The capture needs scene content

Phases 4-7 need an image with something in it. The product is a PNG decoded from
the flatsat's simulated MultiScape200. If the simulated camera returns a blank
frame, MobileSAM finds nothing to segment and the job stops in phase 4 with a
clear error. Ask the platform operator to confirm the camera produces scene
content before running this example.

## Phase 7 can wait for the relay

Downlink completion depends on orbital geometry, not only network speed. The
spacecraft can transmit only when a usable relay is within the antenna's field
of view and the spacecraft is pointed toward it. A session may therefore remain
`queued` for much of an orbit. `DOWNLINK_DEADLINE_SECONDS` limits how long the
job waits.
