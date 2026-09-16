# Full-pipeline imaging CONOPS

This advanced example runs a complete imaging concept of operations (CONOPS) as
one job in your tenant. It plans a capture, processes the image on a GPU, records
the spacecraft telemetry, creates an AI report, and submits the results for
downlink.

:::warning Single-tenant experiment
Run this example only on an approved single-tenant flatsat. Before starting,
ask the platform operator to confirm that:

- camera-service has live Copernicus access;
- your tenant has `telemetry.read` and `ai.inference.invoke`; and
- relay downlink is available for this test.

Downlink sessions are not durable or tenant-isolated, and `completed` does not
prove that a specific file reached its destination. Keep the results in tenant
storage even when downlink reports success.
:::

Everything you need is in `docs/examples/conops-imaging/`:

| File | Purpose |
| --- | --- |
| `conops_imaging.py` | Runs the workflow and receives the captured image. |
| `Dockerfile` | Builds the application on the OmniCloud PyTorch base image. |
| `image-build.yaml` | Describes how to build the container image. |
| `workload.yaml` | Describes the GPU job. Replace `tenant-a` before submitting it. |
| `mobile_sam.pt` | MobileSAM model weights, downloaded separately before the build. |

Run the commands from the `omnisat-public` repository root so the
`docs/examples/conops-imaging/...` paths below resolve.

The job has eight phases:

| Phase | What happens |
| --- | --- |
| 0 `plan` | Ask when the catalog targets will next be visible, then choose the earliest window with enough time to point the spacecraft. |
| 1 `task` | Put the camera in `idle` and request one image of the selected target. |
| 2 `slew` | Wait for the window while reporting the current pointing error. |
| 3 `capture` | Receive the image through the job's callback endpoint. |
| 4 `segment` | Use MobileSAM on the GPU to segment the image. |
| 5 `characterise` | Query historical telemetry to describe the spacecraft during the pass. |
| 6 `analyse` | Ask the platform AI service to write a short observation report. |
| 7 `downlink` | Submit the image, report, and pass record for downlink and monitor each transfer. |

The camera calculates target visibility using the same orbit and elevation
settings it uses for capture, so the job does not need its own orbit model. You
can submit the job at any time; it selects the next suitable window. In previous
tests, the wait was usually about 11 minutes and never more than 67 minutes.

Every wait has a deadline. If a deadline expires, the final log says what the
job was waiting for and what the camera last reported.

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
cc-cli> build create docs/examples/conops-imaging/image-build.yaml --idempotency-key conops-imaging-v1
cc-cli> build wait YOUR_BUILD_ID --timeout 3600
cc-cli> build logs YOUR_BUILD_ID
```

## 3. Run it

Edit these three values in `workload.yaml` before submitting it:

| Setting | Example value | What to change |
| --- | --- | --- |
| Workload image | `registry.dphi.space/tenant-a/conops/imaging:v1` | Replace `tenant-a` with your Tenant ID. Keep the tag equal to the tag in `image-build.yaml`. |
| Camera callback | `http://conops-driver.tenant-a.svc.dphi.space:8080/webhook/image` | Replace `tenant-a` with your Tenant ID. This address stays inside OmniCloud. |
| Downlink callback | `https://example.invalid/replace-with-public-downlink-webhook` | Replace the whole value with a public HTTPS webhook that the satellite's on-board computer (OBC) can reach. |

### Connections and callbacks

```mermaid
flowchart TD
    job["conops-driver job<br/>GPU + callback on port 8080"]
    gateway["OmniCloud gateway"]
    camera["Camera service"]
    telemetry["Telemetry service"]
    ai["AI inference"]
    downlink["Downlink service"]
    storage["Tenant storage"]
    obc["Satellite OBC"]
    webhook["Public HTTPS webhook"]

    job -->|"plan and task capture"| gateway
    gateway --> camera
    camera -.->|"captured image<br/>internal callback"| job
    job -->|"query pass"| gateway
    gateway --> telemetry
    job -->|"request report"| gateway
    gateway --> ai
    job -->|"submit files and poll status"| gateway
    gateway --> downlink
    job -->|"save results"| storage
    downlink -->|"send artifacts"| obc
    obc -.->|"delivery callback"| webhook
```

OmniCloud creates the job's temporary internal address before starting the job.
The camera sends the captured image to port `8080` at that address. Camera
callbacks to other ports are blocked.

The camera callback does not authenticate requests, so the job accepts an image
only when its capture name matches the unique name requested by this run. The
job starts listening before it asks the camera to take an image.

The downlink callback is different. It is sent by the satellite OBC from outside
OmniCloud, so it must use a public HTTPS address. The job does not rely on that
callback; it checks each downlink session through the API instead.

```text
cc-cli> run create docs/examples/conops-imaging/workload.yaml --idempotency-key conops-imaging-run-v1
cc-cli> run logs YOUR_RUN_ID --component-name conops-driver
cc-cli> run wait YOUR_RUN_ID --timeout 86400
```

While phase 2 runs, the flatsat Grafana dashboard shows the spacecraft turning
toward the target. The `3DSat`, `Yaw-Pitch-Roll`, pointing-error, and target
visibility panels show the same activity reported in the job logs.

### Optional settings

You can add these environment variables to the `conops-driver` component:

| Variable | Purpose |
| --- | --- |
| `TARGET_NAME`, `TARGET_LAT`, `TARGET_LON` | Use one target instead of choosing from the catalog. Set both coordinates together. |
| `ACCESS_HORIZON_SECONDS` | Set how far ahead the camera searches for a suitable window. |
| `MIN_WINDOW_SECONDS` | Set the shortest capture window the job will prefer. |
| `POLL_SECONDS` | Set how often the job checks camera and downlink status. |
| `WAIT_SLACK`, `WAIT_MARGIN_SECONDS` | Increase the capture deadline when mission time is running slowly. |
| `PASS_STEP_SECONDS`, `PASS_MAX_POINTS` | Control the resolution and maximum size of the telemetry query. |
| `PASS_QUERY_SLACK_SECONDS` | Include telemetry from shortly after the image arrives. |
| `PASS_RELAY_DEADLINE_SECONDS` | Set how long phase 5 waits for delayed telemetry. |
| `VLLM_URL`, `VLLM_MODEL` | Select the AI endpoint and text model used for the report. |
| `DOWNLINK_DEADLINE_SECONDS` | Set the maximum wait for each downlink session. |

## 4. Retrieve the result

```text
cc-cli> storage files default conops-imaging-run
cc-cli> storage downlink default conops-imaging-run/YOUR_IMAGE_NAME-segmented.jpg ./segmented.jpg
cc-cli> storage downlink default conops-imaging-run/YOUR_IMAGE_NAME-report.txt ./report.txt
cc-cli> storage downlink default conops-imaging-run/YOUR_IMAGE_NAME-pass.json ./pass.json
```

The job always writes `<image-name>-pass.json` to tenant storage. If telemetry
was unavailable, the file explains why and the job does not submit that file for
downlink.

After the job exits, OmniCloud removes its temporary callback address. The run
may report `Completing` during this cleanup before it reaches `Succeeded`.

## Before you rerun it

Wait until the previous run reaches `Succeeded` before starting another one.
Runs use the same callback name, `conops-driver`, so a second run cannot start
until OmniCloud removes the first run's callback address. Starting too early
returns `ChildOwnershipConflict`.

```text
cc-cli> run wait YOUR_RUN_ID --timeout 86400
cc-cli> run create docs/examples/conops-imaging/workload.yaml --idempotency-key conops-imaging-run-v2
```

After every source change, choose a new `image.tag` in `image-build.yaml` and use
the same tag in `workload.yaml`. Workers cache images by tag, so reusing a tag
can silently run an older build.

## How the telemetry phase works

Phase 5 makes one historical query for the period between camera tasking and one
minute after the image arrives:

```text
GET /telemetry/api/v1/telemetry/metrics/range
    ?query=telemetry_value{name=~"obc\\.subsystem\\.telemetry\\.dphicam\\.pointing_error_deg|..."}
    &start=<wall epoch>&end=<wall epoch>&step=5s
```

The response describes the spacecraft during the pass, including pointing
error, body rate, wheel saturation, battery use, and ground position. The job
stores the full series and gives a short summary to the AI model.

Camera data and historical telemetry provide independent measurements of
pointing error and location. Small differences are expected because the two
paths sample the spacecraft at different times. The report keeps both values so
you can compare them.

Do not use `captured_images_count` from historical telemetry to confirm that an
image was taken. That value can remain unchanged even after a confirmed capture.
The pass file includes the raw series but does not calculate an exposure count
from it. The report also uses pointing error at capture and peak pointing error,
not the minimum value, because an idle camera can report a misleading zero.

### Why phase 5 may wait

Telemetry can arrive several seconds after the image callback. A query made
immediately can return HTTP `200` with valid but incomplete data. The job repeats
the query until samples cover the requested period. If the data does not catch
up before `PASS_RELAY_DEADLINE_SECONDS`, the job saves the partial telemetry
instead of discarding it.

### Mission time and wall time

The camera plans and captures using mission time, which the simulator may run
faster than real time. The telemetry database uses wall-clock timestamps from
when each sample was stored. Phase 5 therefore uses `time.time()` values recorded
when the camera was tasked and when the image arrived. Using a mission timestamp
could return HTTP `200` with no samples, so the job treats an empty result as
missing telemetry rather than as a series of zeroes.

Historical telemetry is for describing a completed pass, not controlling the
spacecraft. Phase 2 reads current pointing status from the camera API instead.
If telemetry returns `403`, `503`, or another error, the job records the reason
in `<image-name>-pass.json` and continues. AI analysis follows the same rule: a
failed report does not discard an image that was already captured.

## The capture has to be a real one

Phases 4-7 need a real image. When camera-service uses
`copernicus.offlineStub=true`, it returns a small placeholder JPEG instead of a
Copernicus image. MobileSAM cannot segment that placeholder, so the job stops in
phase 4 with a clear error. Ask the platform operator to enable live Copernicus
access before running this example.

## Phase 7 can wait for the relay

Downlink completion depends on orbital geometry, not only network speed. The
spacecraft can transmit only when a usable relay is within the antenna's field
of view and the spacecraft is pointed toward it. A session may therefore remain
`queued` for much of an orbit. `DOWNLINK_DEADLINE_SECONDS` limits how long the
job waits.
