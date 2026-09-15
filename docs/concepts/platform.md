# OmniSat and OmniCloud

OmniSat is DPhi Space's satellite platform. OmniCloud is the application
platform that lets customers run their own software on OmniSat-compatible
compute without receiving access to the underlying Kubernetes cluster.

The controlled pilot currently targets a ground-based **flatsat**: hardware and
services used to represent the satellite environment on the ground. The pilot
is intended to make applications portable to a later flight environment, but
the documentation does not claim that flatsat runs execute in orbit.

## The basic workflow

```mermaid
flowchart LR
    A[Prepare an image] --> B[Describe a workload]
    B --> C[Submit a run]
    C --> D[Observe status and logs]
    D --> E[Retrieve results]
```

An **image** packages your program and its dependencies. A **workload** says
which image to start and what resources it needs. A **run** is one execution of
that workload. Runs are asynchronous: submitting one creates an observable Run
ID, and execution happens afterward.

Use `cc-cli` to build images, manage files, submit workloads, and observe runs.
A running workload can also call selected OmniCloud APIs with credentials that
the platform injects at runtime.

## Isolation and networking

Your **Tenant ID** identifies your organization's isolated OmniCloud workspace.
Workload definitions, runs, storage, registry images, and runtime credentials
belong to that tenant.

Workloads do not have unrestricted network access. They can resolve DNS, sign
in using their machine identity, call the platform gateway, and communicate
with permitted workloads in the same tenant. Do not design a workload that
downloads arbitrary internet dependencies while it runs; include dependencies
in the image instead.

## What the platform does not provide

The current pilot does not provide calendar or cron scheduling. You start each
run when it is needed. A customer dashboard and raw RF sensor access are also
not available; use `cc-cli` and the documented APIs instead.
