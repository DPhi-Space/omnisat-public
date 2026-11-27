# Pilot capabilities

OmniCloud capabilities are features your tenant is permitted to use. Pilot
access can differ between tenants.

| Feature | Pilot maturity | How you use it |
| --- | --- | --- |
| Workload runs | Available | Submit and observe jobs or services with `omnicloud-cli`. Run records are retained for seven days. |
| Image builds and registry | Available | Build from live stored source and use the tenant-qualified image in a workload. Do not change source during a build. |
| Storage | Available | Exchange files through `default` or named volumes; explicitly mount named volumes in workloads. Requested capacity is not a hard byte cap. |
| Storage management | Available | Create/delete customer-owned volumes, independently of listing, uplink, and downlink permissions. Deletion is asynchronous and permanent, without platform backups or recovery. |
| LLM inference | Available | List models and send chat requests from an authenticated workload. The single-request example was validated on Thor Stable in DEV. |
| GPU workloads | Available | A runnable request example is published, but usable GPU execution still requires test environment validation. |
| Imaging | Available | Capture Request API from a workload; an operator-approved OmniCloud test environment example selects a target and retrieves a verified TIFF Product. |
| Current orbital state | Requires upgraded GSM | Read simulated position, velocity and ground location with `telemetry orbit`, including outside contact. |
| Historical telemetry | Available | A finite workload queries retained metrics and logs for analysis, never current control. |
| Full-pipeline imaging CONOPS | Available | Composes imaging, GPU segmentation, a capture-window record, LLM inference, and stored results. Current end-to-end validation is pending. |

The [full-pipeline imaging CONOPS](../examples/conops-imaging/README.md) is a full and advanced example usage
that showcases the full capabilities onboard OmniSat.

Workload machine identities cannot manage volumes. Storage listing covers
list/get/summary, while uplink and downlink remain separate permissions. `default`, external
volumes, running workloads, and current Workload Definition references are protected
from deletion; transfers can be interrupted by accepted deletion. See
[Storage](storage.md) for lifecycle and capacity accounting details.
