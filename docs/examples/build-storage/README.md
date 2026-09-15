# Build and storage example

This directory contains the files used by
[Build an image and retrieve an artifact](../../guides/image-builds-storage.md):

- `Dockerfile` builds from the pilot-approved PyTorch base image.
- `app.py` writes a small result to `/data/results/build-demo.txt`.
- `image-build.yaml` describes the storage paths and registry destination.
- `workload.yaml` shows the fully qualified image for the example `tenant-a`.
  Replace its complete image value with the `image` field returned by your
  successful build.

The build destination `demo/hello` is tenant-relative. OmniCloud publishes it
as `registry.dphi.space/<tenant-id>/demo/hello:v1`; workload specifications use
that fully qualified value.

Follow the linked guide from the repository root. The example is not submitted
automatically and contains no credentials.
