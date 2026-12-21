# Build an image and retrieve an artifact

import BuildAccepted from '../_partials/cli-output/_build-accepted.md';
import BuildDetail from '../_partials/cli-output/_build-detail.md';
import Images from '../_partials/cli-output/_images.md';
import StorageDownlink from '../_partials/cli-output/_storage-downlink.md';

This guide follows one complete workflow: uplink source, build an image, run
that image, write a result to `/data`, and downlink the result.

The files are under `docs/examples/build-storage/`. Run these commands from the
repository root in an interactive `omnicloud-cli` session. Before a REAL uplink,
check the [station profile and client requirements](#real-file-transfers).

## 1. Inspect storage

Confirm that the `default` volume is available:

The CLI's [volume details](../reference/cli-output.md#volume-readiness) and
[capacity summary](../reference/cli-output.md#storage-capacity-summary) examples
show where to read readiness and limits; the sample named volume is `results`.

```text
dphi> storage list
dphi> storage get default
dphi> storage summary
```

This example omits `mounts`, preserving `default` at `/data`. A `Bound` volume
can still have file `accessPhase` `Pending`, `Failed`, or `Ready`; check for
`Ready` before uplinking. Requested capacity is not a hard byte cap or
actual file usage. Summary active totals/counts exclude terminating volumes,
but quota includes their requested capacity until removal.

For `create NAME SIZE`, paginated `list --limit/--cursor`, and
`delete NAME --yes`, follow the [named mount walkthrough](../examples/workloads/storage/README.md).
Deletion is asynchronously accepted, permanent, has no platform backups or
recovery, and may interrupt transfers. `default`, external ownership, running
workloads, and current Workload Definition references are protected. See the
[volatile-environment guidance](../concepts/space-environment.md).

## 2. Uplink the build context

Review the [build dependency guidance](../concepts/images.md#build-dependencies)
when preparing a workload for flight.

Uplink the Dockerfile and application into one remote directory:

```text
dphi> storage uplink default docs/examples/build-storage/Dockerfile builds/demo/Dockerfile
dphi> storage uplink default docs/examples/build-storage/app.py builds/demo/app.py
dphi> queue list uplink
```

Wait for both uploads to finish successfully before listing the directory or
starting the build. Commands run independently of the uplink queue.

```text
dphi> storage files default builds/demo
```

## 3. Start the image build

Use `docs/examples/build-storage/image-build.yaml` to submit the build:

```yaml
volume: default
dockerfilePath: builds/demo/Dockerfile
contextPath: builds/demo
image:
  repository: demo/hello
  tag: v1
```

`dockerfilePath` and `contextPath` are relative to the remote `default` volume.
They match the paths from the uplink step. Pass the local YAML file to
`build create`:

<BuildAccepted />

```text
dphi> build wait 01K9A000000000000000000002
```

If the build fails, inspect it before continuing:

```text
dphi> build get 01K9A000000000000000000002
dphi> build logs 01K9A000000000000000000002
```

A successful build reports an image reference and immutable digest:

<BuildDetail />

You can also list the published image:

```text
dphi> image list --repository demo/hello
```

<Images />

The build manifest uses the tenant-relative repository `demo/hello`. OmniCloud
prepends the registry host and your Tenant ID when it publishes the image. For
example, a build for `tenant-a` reports:

```text
registry.dphi.space/tenant-a/demo/hello:v1
```

The `image list --repository` filter remains tenant-relative, so use
`demo/hello` there rather than the fully qualified reference.

## 4. Put the image in the workload

The included workload is configured with the example tenant `tenant-a`:

```yaml
spec:
  components:
    - name: artifact-demo
      mode: job
      image: registry.dphi.space/tenant-a/demo/hello:v1
```

Open `docs/examples/build-storage/workload.yaml` and replace its complete
`image` value with the `image` field returned by your successful build. This is
important even when the repository and tag are unchanged, because your Tenant
ID is part of the published image path.

After changing sources, wait for a new Image Build to succeed before submitting
a new Run. You can reuse the same tag: new workload containers resolve it through
the registry on every start, including restarts. Registry availability is required;
cached layers may still be reused after resolution. Moving a tag does not restart
running containers. Use `repository@sha256:...` with the successful build's digest
when you need a fixed image identity across starts.

Existing native Jobs and Deployments created before this freshness fix retain
their previous pull policy after an upgrade. Submit a new Run to use the fix.

## 5. Run the image

```text
dphi> run create docs/examples/build-storage/workload.yaml --idempotency-key demo-run-v1
dphi> run wait YOUR_RUN_ID
dphi> run logs YOUR_RUN_ID
```

:::warning CPU-only example: the NVIDIA startup warning is expected

This workload intentionally omits `gpuRequest` and runs without GPU access.
The PyTorch base image includes GPU software, but choosing that image does not
request a GPU. Its startup checks may print:

```text
WARNING: The NVIDIA Driver was not detected. GPU functionality will not be available.
```

This example only writes a text file and does not need a GPU. Keep the workload
CPU-only; check that the Run reaches `Succeeded` and retrieve its output below.
For a GPU application, request `gpuRequest: true` on the workload component and
verify CUDA access, as shown in the [GPU guide](ai-gpu.md#request-gpu-capacity).

:::

The application creates `/data/results/build-demo.txt`. Wait for `Succeeded`
before treating it as final output.

## 6. Downlink the artifact

```text
dphi> storage files default results
dphi> storage downlink default results/build-demo.txt ./build-demo.txt
```

The [stored-file tree](../reference/cli-output.md#stored-files) shows the remote
path and size. A completed downlink returns:

<StorageDownlink />

Open `build-demo.txt` locally. It should contain:

```text
artifact built and run by OmniCloud
```

## Build safety

`contextPath` limits the files visible to the builder. Keep everything copied
by the Dockerfile inside that path. The source is not snapshotted, so do not
modify it while the build is active.

Never put passwords, tokens, or credentials in build arguments, Dockerfiles,
source files, or CLI arguments. Contact
[software@dphispace.com](mailto:software@dphispace.com) if a build requires a
private dependency.

## Dependencies and package caches

Packaging dependencies into the application image remains the recommended way
to make runs repeatable. Local Python/pip and apt package caches support
dependency installation during builds. Their contents may currently be empty or
incomplete and will be populated alongside users' needs. They do not provide
unrestricted internet access or make uncached packages automatically available.
Request a missing package, version, or special requirement through
[software@dphispace.com](mailto:software@dphispace.com). No package-cache URL
or installation command is required for the current customer workflow.

### REAL file transfers

Use the updated CLI supplied for your spacecraft. Older clients may wait
without sending the file or receive an upgrade message when requesting a REAL
transfer. After updating, check the destination before retrying an earlier
attempt. DEV transfers use the direct path.

**Before your operator enables the SoftSat v2 station profile**, finish pending
transfers and update every CLI checkout used by you or your scripts. An
older client can wait indefinitely for permission to send while the station
waits for your file.

Use the revision your operator confirms supports station transfers. Follow
the [standard update instructions](../getting-started.md#install-and-sign-in)
only once that revision is available on `main`. If your operator supplies a
separate checkout, run `bash scripts/setup.sh` there. Check `git rev-parse HEAD`
in the directory you launch from and restart with `./run.sh`. The startup
notice compares your checkout with `main` but cannot verify compatibility
with the station.

The commands are the same in REAL and DEV. DEV goes directly to the same
tenant storage when authorized. Switching modes affects future commands only.

```text
storage uplink default input.json inputs/input.json
storage downlink default outputs/result.tif result.tif
```

In REAL mode, leave the CLI running. Your request can wait for several
contacts. Ground coordinates new work over GEO ISL (shown as `waiting_idrs`
or `IDRS` during preparation). The S and X queues run independently and can
continue without GEO once prepared. A predicted pass cannot guarantee usable airtime. Scheduled
activities and battery recovery can interrupt station pointing.

- **Uplink** stages one nonempty file at the station. The default limit is
  500 MB (500,000,000 bytes). While the ticket is active, S-band can resume
  at the same station after a contact interruption. Import needs GEO again,
  even after radio progress reaches 100%. The spacecraft checks the destination
  and permissions at import. Wait for confirmation before starting a dependent
  job. A failed import requires a new submission. If the result is unknown,
  inspect the destination before deciding whether to retry.
- **Downlink** stages the file or directory archive onboard. The default limit
  is 1 GB (1,000,000,000 bytes) including archive overhead. One X attempt
  must arrive intact. If there is no receipt, Ground may need GEO to confirm
  the failure. After an explicit missed-receipt error, repeat `storage downlink`
  for a new ticket starting at byte zero. The CLI checks the received size
  and checksum before replacing a local file.
- **Cancellation** with `queue cancel ID` asks Ground to stop a waiting transfer.
  Check the result. If onboard work may have started or the reply is lost,
  the interactive CLI pauses that queue. Inspect `queue list` and the affected
  files. If the outcome is still uncertain, contact support before submitting
  another transfer. Once resolved, use `queue resume uplink` or
  `queue resume downlink` in the original mode. Pending work continues
  without replaying that transfer. Cleanup or confirmation can wait for GEO.

The simulated gross rates are 800 kbit/s for S and 350 Mbit/s for X.
A 10 MB upload needs at least 100 seconds of usable S airtime, plus staging,
contact waits and import. A Ground restart loses the ticket. Check the
destination before resubmitting an upload. The default onboard reservation
lasts up to 48 hours. Temporary radio copies can remain for 48 hours after
the last transfer activity.

Other pilot deployments may use the earlier multi-pass download model. DEV mode
retains its direct route.
