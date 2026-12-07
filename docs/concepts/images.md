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

Connected dependency fetching is enabled separately for Docker base images,
Python wheels, and APT packages. Your tenant may have access to some or all of
these dependency types. For each enabled type, OmniCloud reuses cached
dependencies and fetches eligible dependencies on a cache miss. The first
build with a new dependency may take longer.

| Dependency | What to use in your Dockerfile | Where OmniCloud fetches it |
| --- | --- | --- |
| Docker base image | `FROM registry.dphi.space/base/<image>:<tag>` | Linux ARM64 Docker Official Images on Docker Hub |
| Python package | `pip install <package>` | Public PyPI, compatible wheels only |
| Debian package | `apt-get update` and `apt-get install <package>` on Debian 12 Bookworm | Signed Debian archives at `deb.debian.org` for `main`, updates, and security |
| Ubuntu package | `apt-get update` and `apt-get install <package>` on Ubuntu 24.04 Noble | Signed Ubuntu ARM64 archives at `ports.ubuntu.com` for `main`, updates, and security |

This example requires all three dependency types to be enabled for your tenant.
It uses a shared Debian-based Python image, a Python wheel, and a Debian package.

```dockerfile
FROM registry.dphi.space/base/python:3.12-slim-bookworm

RUN pip install six==1.17.0

RUN apt-get update && apt-get install -y hello \
    && rm -rf /var/lib/apt/lists/*
```

If a dependency is unavailable, use `build logs BUILD-ID` to identify it.
Share the Build ID and the exact image tag or package version with support.
