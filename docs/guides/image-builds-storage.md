# Build an image and retrieve an artifact

**Pilot status: validated on the flatsat.**

This guide follows one complete workflow: upload source, build an image, run
that image, write a result to `/data`, and download the result.

The files are under `docs/examples/build-storage/`. Run these commands from the
repository root in an interactive `cc-cli` session.

## 1. Inspect storage

Confirm that the `default` volume is available:

```text
cc-cli> storage list
cc-cli> storage get default
cc-cli> storage summary
```

This example omits `mounts`, preserving `default` at `/data`. A `Bound` volume
can still have file `accessPhase` `Pending`, `Failed`, or `Ready`; check for
`Ready` before uploading. Requested capacity is not a hard byte cap or
actual file usage. Summary active totals/counts exclude terminating volumes,
but quota includes their requested capacity until removal.

For `create NAME SIZE`, paginated `list --limit/--cursor`, and
`delete NAME --yes`, follow the [named mount walkthrough](../examples/workloads/storage/README.md).
Management is human-only and independent of listing, upload, and download.
Deletion is asynchronously accepted, permanent, has no platform backups or
recovery, and may interrupt transfers. `default`, external ownership, running
workloads, and current Workload Definition references are protected. See the
[volatile-environment guidance](../concepts/space-environment.md).

## 2. Upload the build context

Upload the Dockerfile and application into one remote directory:

```text
cc-cli> storage uplink default docs/examples/build-storage/Dockerfile builds/demo/Dockerfile
cc-cli> storage uplink default docs/examples/build-storage/app.py builds/demo/app.py
cc-cli> storage files default builds/demo
```

## 3. Start the image build

The included build request points at those uploaded paths:

```text
cc-cli> build create docs/examples/build-storage/image-build.yaml --idempotency-key demo-image-v1
cc-cli> build wait YOUR_BUILD_ID
```

If the build fails, inspect it before continuing:

```text
cc-cli> build get YOUR_BUILD_ID
cc-cli> build logs YOUR_BUILD_ID
```

A successful build reports an image reference and immutable digest. You can
also list the published image:

```text
cc-cli> image list --repository demo/hello
```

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

## 5. Run the image

```text
cc-cli> run create docs/examples/build-storage/workload.yaml --idempotency-key demo-run-v1
cc-cli> run wait YOUR_RUN_ID
cc-cli> run logs YOUR_RUN_ID
```

The application creates `/data/results/build-demo.txt`. Wait for `Succeeded`
before treating it as final output.

## 6. Download the artifact

```text
cc-cli> storage files default results
cc-cli> storage downlink default results/build-demo.txt ./build-demo.txt
```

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
