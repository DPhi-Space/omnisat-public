# OmniCloud Platform Capabilities

OmniCloud is one tenant-scoped platform. Its capabilities compose into a customer workflow rather than operating as separate customer products.

| Capability | Customer use |
| --- | --- |
| Workloads | Submit an ad hoc Workload Run or start a reusable Workload Definition. |
| Image Builds and registry | Build a container image from Tenant storage and use its confirmed digest. |
| Tenant storage | Upload build inputs, exchange workload artifacts, and retrieve results. |
| AI inference | Use the Platform's approved model through `cc-cli` or workload code. |
| Imaging | Plan a camera access window, task an acquisition, and observe its status from workload code. |
| Historical telemetry | Query retained measurements and logs to characterize a completed activity. |
| Relay downlink | Request relay transmission and observe its tracking session from workload code. |

Every interactive customer operation goes through `cc-cli` as a Tenant User. Workload code can make advanced calls through `https://api.dphi.space` with the Default Workload Machine Account supplied by OmniCloud. It must not embed a Tenant User password or manage workload credentials.

Satellite control, Platform provisioning, and infrastructure operations are not customer capabilities.
