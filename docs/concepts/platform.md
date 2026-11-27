# OmniSat and OmniCloud

OmniSat is DPhi Space's spacecraft in orbit. OmniCloud is the application
platform that lets customers run their own software on OmniSat-compatible
compute.

The OmniCloud test environment is a ground-based environment for developing and testing
space applications. [Space environment and simulation](space-environment.md)
explains the communication, imaging, and shared-resource behavior it models.

## The programming model

A **workload** describes what OmniCloud should execute. Its YAML lists one or
more **components**. Each component selects a container image, a command, and
resources such as CPU, memory, or a GPU. A container image packages the program
and its dependencies. Use an existing image or [build an image](../guides/image-builds-storage.md)
when you need to package your own code.

Submit the YAML with `run create` for an **ad hoc Run**, or save it as a named
**Workload Definition** with `workload create`. Creating a definition also
starts its first Run. Later, `workload start` starts another Run from that
definition. A **Run** is one execution and has its own Run ID, status, and logs.
Submission is asynchronous. Use the Run ID to check what happened after
OmniCloud accepted the request.

```mermaid
flowchart LR
    I[Container image] --> C[Component in workload YAML]
    C --> R[Run]
    R --> L[Status and logs by Run ID]
    W[Your workstation] -->|uplink input| V[Tenant storage volume]
    V -->|mount exposes input| R
    R -->|write output through mount| V
    V -->|downlink output| W
```

**Diagram in words:** workload YAML tells OmniCloud which image each component
runs. A Run ID identifies one execution and lets you inspect its status and
logs. The workstation uplinks input to a tenant volume. The Run reads and
writes files through a mount, and the workstation downlinks the output.

## Example: process a file and retrieve the result

1. Choose an image containing your program and describe its command in workload
   YAML. Tell the program which input to read and where to write its output.
2. Uplink a file to `default` as `inputs/input.txt`. A **storage mount** makes a
   tenant volume available at a path inside a component. With no mounts
   specified, `default` is mounted at `/data`, so the program reads
   `/data/inputs/input.txt`. An empty mount list attaches no storage. An
   explicit list replaces the default mount. See [Storage](storage.md).
3. Submit the YAML and use the Run ID to inspect status and logs. Let the
   program write its result to `/data/results/output.txt`.
4. After the Run succeeds, downlink `results/output.txt` from the same volume.
   The remote path is relative to the volume. Logs are retrieved separately
   with `run logs`.

When asking a coding agent to prepare a workload, specify the image or build
context, the component command and resources, the input volume and paths, the
output to retrieve, and whether you want an ad hoc Run or a reusable definition.
See [Run workloads](../guides/workloads.md) for the CLI commands and
[Workload manifest](../reference/workload-manifest.md) for the YAML fields.

## Isolation and networking

Your **Tenant ID** identifies your organization's isolated OmniCloud workspace.
Workload definitions, runs, storage, registry images, and runtime credentials
belong to that tenant.

Workloads do not have unrestricted network access. They can resolve DNS, sign
in using their machine identity, call the platform gateway, and communicate
with permitted workloads in the same tenant. Package dependencies into the
application image for repeatable runs. Local Python/pip and apt package caches
support dependency installation, but their contents may be empty or incomplete
while they are populated alongside users' needs. Local caches do not provide
unrestricted internet access or guarantee that an uncached package is
available. Request missing packages, versions, or special requirements at
[software@dphispace.com](mailto:software@dphispace.com).
