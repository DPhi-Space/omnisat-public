# Full-pipeline imaging CONOPS

For the CLI formats used in this workflow, compare [build results](../../reference/cli-output.md#published-build),
[run status](../../reference/cli-output.md#run-status),
[program logs](../../reference/cli-output.md#program-logs), and
[file-transfer results](../../reference/cli-output.md#downlink-result).
These fictional examples illustrate CLI formatting only, not this scenario's
end-to-end validation or the dashboard/relay payload format.

This advanced example runs a complete imaging concept of operations (CONOPS) as
one job in your tenant. It requests a capture, processes the image on a GPU,
records the capture window, asks a vision model to describe the image, and
submits the results for downlink.

:::warning Single-tenant experiment
Run this example only on an approved single-tenant flatsat. Before starting,
ask the platform operator to confirm that:

- your tenant has `camera.capture.write`, `camera.request.read`,
  `camera.product.read`, `orbit.passes.read`, and `ai.inference.invoke`, plus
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
| `dashboard.py` | Local webhook and page that show the results. |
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
| 3 `fetch` | Fetch the product and verify its size and checksum. |
| 4 `segment` | Use MobileSAM on the GPU to segment the image. |
| 5 `characterise` | Write the target name, coordinates, capture start and end, and duration. |
| 6 `analyse` | Send the captured image and the target name to the platform AI service and ask for a description of at most five sentences. |
| 7 `downlink` | Submit the capture, segmentation, description, and pass record for downlink and monitor each transfer. Skipped, with the reason, when downlink-service answers `403`. |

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

## 1. Uplink the build files

The image builder receives only the stored `conops-imaging/` directory, not the
other files in your tenant volume. Uplink the Dockerfile to the volume root and
the application files to that directory:

```text
dphi> storage uplink default docs/examples/conops-imaging/Dockerfile Dockerfile.conops-imaging
dphi> storage uplink default docs/examples/conops-imaging/conops_imaging.py conops-imaging/conops_imaging.py
dphi> storage uplink default docs/examples/conops-imaging/mobile_sam.pt conops-imaging/mobile_sam.pt
dphi> storage files default conops-imaging
```

The target catalog is already included in `conops_imaging.py`, so these are the
only three files you need to uplink.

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
dphi> build create docs/examples/conops-imaging/image-build.yaml --idempotency-key conops-imaging-v1
dphi> build wait YOUR_BUILD_ID --timeout 3600
dphi> build logs YOUR_BUILD_ID
```

## 3. Start the results dashboard

On your computer, start the webhook listener. It opens a page that fills in the
captured image, segmented image, description, and pass record as each one arrives:

```bash
python docs/examples/conops-imaging/dashboard.py
```

The page is at `http://127.0.0.1:8080/`. The listener is at
`http://127.0.0.1:8080/webhook`.

The workload runs inside OmniCloud, and the satellite's on-board computer (OBC)
is what calls the webhook. That address has to be public HTTPS. Leave the
dashboard running, then in a second terminal open a Cloudflare quick tunnel to
port 8080:

```bash
curl -L --output cloudflared \
  https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64
chmod +x cloudflared
./cloudflared tunnel --url http://127.0.0.1:8080
```

Copy the `https://….trycloudflare.com` address it prints and add `/webhook`.
Put that full URL in `DOWNLINK_CALLBACK_URL` in the next step. Keep both the
dashboard and the tunnel running until the page shows the results; relay
delivery waits on a satellite pass. A new tunnel run gets a new address, so
update `DOWNLINK_CALLBACK_URL` if you restart it.

Each delivery is a JSON object with `name` and `content`. `content` is the
base64-encoded file: the capture (`-capture`), the segmentation (`-segmented`),
the description (`-report`), or the pass record (`-pass`).

## 4. Run it

Edit these two values in `workload.yaml` before submitting it:

| Setting | Example value | What to change |
| --- | --- | --- |
| Workload image | `registry.dphi.space/tenant-a/conops/imaging:v1` | Replace `tenant-a` with your Tenant ID. Keep the tag equal to the tag in `image-build.yaml`. |
| Downlink callback | `https://YOUR-NAME.trycloudflare.com/webhook` | Replace the whole value with the Cloudflare tunnel URL ending in `/webhook`. |

### Connections

```mermaid
flowchart TD
    job["conops-driver job<br/>GPU"]
    gateway["OmniCloud gateway"]
    camera["Camera service"]
    orbit["Orbit service"]
    ai["AI inference"]
    downlink["Downlink service"]
    storage["Tenant storage"]
    obc["Satellite OBC"]
    webhook["Results dashboard"]

    job -->|"search target passes"| gateway
    gateway --> orbit
    job -->|"request capture, poll status,<br/>fetch product"| gateway
    gateway --> camera
    job -->|"describe the captured image"| gateway
    gateway --> ai
    job -->|"submit files and poll status"| gateway
    gateway --> downlink
    job -->|"save results"| storage
    downlink -->|"send artifacts"| obc
    obc -.->|"deliver each artifact"| webhook
```

The job only makes outgoing requests to the OmniCloud gateway. The OBC, from
outside OmniCloud, posts each artifact to the dashboard webhook, so that address
has to be public HTTPS. The job also checks each downlink session through the
API.

```text
dphi> run create docs/examples/conops-imaging/workload.yaml --idempotency-key conops-imaging-run-v1
dphi> run logs YOUR_RUN_ID --component-name conops-driver
dphi> run wait YOUR_RUN_ID --timeout 86400
```

While phases 1 and 2 run, the flatsat Grafana dashboard shows the spacecraft
turning toward the target. The `3DSat`, `Yaw-Pitch-Roll`, pointing-error, and
target visibility panels show that slew.

### Optional settings

You can add these environment variables to the `conops-driver` component:

| Variable | Purpose |
| --- | --- |
| `TARGET_NAME`, `TARGET_LAT`, `TARGET_LON` | Use one target instead of choosing from the catalog. Set both coordinates together. |
| `ACCESS_HORIZON_SECONDS` | Set how far ahead, in mission time, the capture may be scheduled. camera-service never searches more than two hours ahead. |
| `MIN_WINDOW_SECONDS` | Set the capture duration, which is also the shortest pass window camera-service accepts. |
| `POLL_SECONDS` | Set how often the job checks capture and downlink status. |
| `WAIT_SLACK`, `WAIT_MARGIN_SECONDS` | Increase the delivery deadline when mission time is running slowly. |
| `VLLM_URL`, `VLLM_MODEL` | Select the AI endpoint and vision model used to describe the image. |
| `DOWNLINK_DEADLINE_SECONDS` | Set the maximum wait for each downlink session. |

## 5. Retrieve the result

The dashboard shows the same four files as the relay delivers them. They are
also kept in tenant storage:

```text
dphi> storage files default conops-imaging-run
dphi> storage downlink default conops-imaging-run/YOUR_IMAGE_NAME.png ./capture.png
dphi> storage downlink default conops-imaging-run/YOUR_IMAGE_NAME-segmented.png ./segmented.png
dphi> storage downlink default conops-imaging-run/YOUR_IMAGE_NAME-report.txt ./report.txt
dphi> storage downlink default conops-imaging-run/YOUR_IMAGE_NAME-pass.json ./pass.json
```

The job always writes `<image-name>-pass.json` to tenant storage and submits it
for downlink with the other results. The file contains the target name,
coordinates, the capture start and end from camera-service, and `duration_s`.

## Before you rerun it

After every source change, choose a new `image.tag` in `image-build.yaml` and use
the same tag in `workload.yaml`. Workers cache images by tag, so reusing a tag
can silently run an older build. Use a new idempotency key for every run:

```text
dphi> run create docs/examples/conops-imaging/workload.yaml --idempotency-key conops-imaging-run-v2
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

## How the pass record and the description are written

Phase 5 reads the delivered `GET /camera/api/v1/capture/status` response and
writes `<image-name>-pass.json` with only:

- `target`, the catalog name
- `coordinates`, as `latitude_deg` and `longitude_deg`
- `start` and `end`, the committed capture window
- `duration_s`, the imaging duration requested for that capture

Phase 6 sends the captured image to the vision model, together with the target
name, and asks for a description of at most five sentences. The request does
not include telemetry or a recommendation. If the model cannot be reached, the
job writes a placeholder report and continues: a failed description does not
discard an image that was already captured.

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
