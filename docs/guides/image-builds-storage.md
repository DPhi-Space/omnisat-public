# Build an image and retrieve an artifact

import BuildAccepted from '../_partials/cli-output/_build-accepted.md';
import BuildDetail from '../_partials/cli-output/_build-detail.md';
import Images from '../_partials/cli-output/_images.md';
import StorageDownlink from '../_partials/cli-output/_storage-downlink.md';

This guide follows one complete workflow: uplink source, build an image, run
that image, write a result to `/data`, and downlink the result.

Run the interactive `omnicloud-cli` commands from the repository root. Keep the
same mode throughout. Before a REAL uplink, check the
[station profile and client requirements](#real-file-transfers).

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

:::warning A DEV uplink can replace a remote file
A one-shot DEV `storage uplink` can replace an existing remote file without a
prompt or warning. Keep the original locally and choose a fresh directory for
each Run. REAL overwrite behavior is unverified.
:::

Choose an identifier **before** uploading. The service assigns the Run ID
later. In a separate local shell at the repository root, run `openssl rand -hex 4`.
Replace the sample `7f3a91bc` everywhere below and in both example YAML files
with your result. The interactive CLI uses the paths you type literally.

Check the remote directory first:

```text
dphi> storage files default build-demo/7f3a91bc
```

Continue only if the CLI reports `Path not found` (HTTP 404) for that directory.
If the directory exists, even if it is empty, choose another identifier.
Resolve any other error before uploading.

In the local shell, create a fresh directory and a small input file. Stop if
`mkdir` reports that the directory already exists.

```bash
mkdir build-demo-7f3a91bc &&
  printf 'Hello from build-demo/7f3a91bc\n' > build-demo-7f3a91bc/message.txt
```

In the CLI, upload the source files and the message. Only `source/` goes into
the build context. The workload will read the message from `inputs/` at runtime.

```text
dphi> storage uplink default docs/examples/build-storage/Dockerfile build-demo/7f3a91bc/source/Dockerfile
dphi> storage uplink default docs/examples/build-storage/app.py build-demo/7f3a91bc/source/app.py
dphi> storage uplink default ./build-demo-7f3a91bc/message.txt build-demo/7f3a91bc/inputs/message.txt
dphi> queue list uplink
```

Wait for all three uploads to finish successfully before listing the directory
or starting the build. Commands run independently of the uplink queue.

```text
dphi> storage files default build-demo/7f3a91bc
```

## 3. Start the image build

Use `docs/examples/build-storage/image-build.yaml` to submit the build:

```yaml
volume: default
dockerfilePath: build-demo/7f3a91bc/source/Dockerfile
contextPath: build-demo/7f3a91bc/source
image:
  repository: demo/hello
  tag: v1
```

`dockerfilePath` and `contextPath` are relative to the remote `default` volume.
Check that both match the uploaded source directory.

Use `demo-image-7f3a91bc` for the build and `demo-run-7f3a91bc` for the
Run, substituting your identifier in both idempotency keys. For a new Run,
choose a fresh identifier. If a submission has an uncertain outcome, follow
the [same-key retry guidance](workloads.md#choose-idempotency-keys).

Submit the local build manifest:

<BuildAccepted />

Use the Build ID from your acceptance receipt for `YOUR_BUILD_ID`.

```text
dphi> build wait YOUR_BUILD_ID
```

If the build fails, inspect it before continuing:

```text
dphi> build get YOUR_BUILD_ID
dphi> build logs YOUR_BUILD_ID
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

Open `docs/examples/build-storage/workload.yaml`. Set `DEMO_DIR` to the same
volume-relative directory you used for the uploads. The default mount makes
`build-demo/7f3a91bc/inputs/message.txt` available at
`/data/build-demo/7f3a91bc/inputs/message.txt`.

Pin the image to the successful build. Take its full `image` value, remove
the trailing `:v1`, then append `@` and its complete `digest` including
`sha256:`. Replace the entire example image below with your own reference.

```yaml
spec:
  components:
    - name: artifact-demo
      mode: job
      image: registry.dphi.space/tenant-a/demo/hello@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
      env:
        - name: DEMO_DIR
          value: build-demo/7f3a91bc
```

The digest keeps this Run on the same image even if another build publishes
the same tag. When you change sources, wait for the new build to succeed and
use its digest. Registry access is required at startup.

If you use a tag instead, new workload containers resolve the tag at each
start, including restarts. Moving the tag leaves running containers on their
current image. Submit a new Run to pick up the new image.

## 5. Run the image

Use the Run ID from `run create` for `YOUR_RUN_ID`.

```text
dphi> run create docs/examples/build-storage/workload.yaml --idempotency-key demo-run-7f3a91bc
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

This example only copies a text file and does not need a GPU. Keep the workload
CPU-only; check that the Run reaches `Succeeded` and retrieve its output below.
For a GPU application, request `gpuRequest: true` on the workload component and
verify CUDA access, as shown in the [GPU guide](ai-gpu.md#request-gpu-capacity).

:::

The application copies the input bytes to
`/data/build-demo/7f3a91bc/results/build-demo.txt` and logs the path.
Wait for the Run to reach `Succeeded` before downloading the result.

## 6. Downlink the artifact

```text
dphi> storage files default build-demo/7f3a91bc/results
dphi> storage downlink default build-demo/7f3a91bc/results/build-demo.txt ./build-demo-7f3a91bc/build-demo.txt
```

The [stored-file tree](../reference/cli-output.md#stored-files) shows the remote
path and size. Wait for the downlink to finish successfully. A successful
download atomically replaces any existing file at the local destination.

<StorageDownlink />

In your local shell, compare the input and result:

```bash
sha256sum build-demo-7f3a91bc/message.txt build-demo-7f3a91bc/build-demo.txt
```

Both hashes should match. On macOS, use `shasum -a 256` in place of
`sha256sum`. If the hashes differ, check the Run logs and `DEMO_DIR` before
uploading again. Keep both local files for comparison.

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

Before station transfers are enabled, finish pending transfers and update
every CLI checkout used by you or your scripts. If Ground asks you to upgrade,
it has rejected that request before creating a ticket. Check the destination
of any earlier attempt with an uncertain outcome before retrying.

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
storage uplink default input.json build-demo/7f3a91bc/inputs/input.json
storage downlink default build-demo/7f3a91bc/results/result.tif result-7f3a91bc.tif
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
- **Downlink** stages a nonempty file or a directory archive onboard. A
  zero-byte file can be refused during preparation. The default limit is
  1 GB (1,000,000,000 bytes) including archive overhead. One X attempt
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
