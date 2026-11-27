# OmniSat and OmniCloud

OmniSat is DPhi Space's spacecraft in orbit. OmniCloud is the application
platform that lets customers run their own software on OmniSat-compatible
compute.

The OmniCloud test environment is a ground-based environment for developing and testing
space applications. [Space environment and simulation](space-environment.md)
explains the communication, imaging, and shared-resource behavior it models.

## The basic workflow

```mermaid
flowchart LR
    A[Prepare an image] --> B[Describe a workload]
    B --> C[Submit a run]
    C --> D[Observe status and logs]
    D --> E[Retrieve results]
```

**Diagram in words:** prepare an image, describe the workload, submit it, observe it,
then retrieve the results. A Run ID is created at submission and is used while observing it.

An **image** packages your program and its dependencies. A **workload** says
which image to start and what resources it needs. A **run** is one execution of
that workload. Runs are asynchronous: submitting one creates an observable Run
ID, and execution happens afterward.

Use `omnicloud-cli` to build images, manage files, submit workloads, and observe runs.
A running workload can also call selected OmniCloud APIs with credentials that
the platform injects at runtime.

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
