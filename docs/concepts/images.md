# Images and builds

A **container image** packages a program, its runtime, and its dependencies.
Each workload component starts from an image so that it receives the same files
and software each time it runs.

OmniCloud can build an image from a Dockerfile and source files in your storage
volume. The builder publishes the result in your tenant's private docker  image registry.

The build request uses a **tenant-relative repository**, such as `demo/hello`.
Do not include the registry host or Tenant ID in that field. OmniCloud prepends
both when it publishes the image:

```text
Build repository:  demo/hello
Published image:   registry.dphi.space/tenant-a/demo/hello:v1
```

Workload specifications use the fully qualified published image. Copy the
build response's `image` field instead of constructing the path yourself.

```mermaid
flowchart LR
    S[Source in storage] --> B[Image build]
    B --> R[Tenant registry]
    R --> W[Workload component]
```

**Diagram in words:** source files in tenant storage are built into an image in the
tenant registry; workload components then start from that published image.

Builds are asynchronous and have their own Build ID, status, and logs. A
successful build returns an immutable **digest**, such as `sha256:...`, which
identifies exact image content. Prefer the confirmed digest when reproducibility
matters; a mutable tag alone does not prove which content was executed.

Compare the CLI's [accepted build](../reference/cli-output.md#build-acceptance),
[successful build with digest](../reference/cli-output.md#published-build), and
[registry listing](../reference/cli-output.md#registry-images) examples.

The build reads the live storage volume when the builder starts. Do not modify
its Dockerfile or context until the build finishes. Build arguments are visible
configuration, not secrets. OmniCloud rejects argument names that resemble
passwords, tokens, credentials, or secrets.

## Build dependencies

### Ground development

During ground development on engineering models, OmniCloud can fetch eligible
build dependencies from these upstream sources:

- Linux ARM64 base images from [Docker Official Images on Docker Hub](https://hub.docker.com/search?image_filter=official).
- Compatible Python wheels from the [Python Package Index (PyPI)](https://pypi.org/).
- Signed Debian 12 (Bookworm) packages from the [Debian archives](https://deb.debian.org/).
- Signed Ubuntu 24.04 (Noble) ARM64 packages from the [Ubuntu Ports archive](https://ports.ubuntu.com/ubuntu-ports/).

This ground-development example installs a Python wheel and a Debian package
in the same image:

```dockerfile
FROM registry.dphi.space/base/python:3.12-slim-bookworm

RUN python -m pip install --no-cache-dir pyserial==3.5

RUN apt-get update \
    && apt-get install -y --no-install-recommends tree \
    && rm -rf /var/lib/apt/lists/*

CMD ["sh", "-c", "python --version && python -c 'import serial; print(serial.__version__)' && tree --version"]
```

### Flight model

The onboard dependency cache is finalized before flight. Send any special
dependency requests to our operators before flight, including the exact version
or image tag your workload needs.
