# Pilot capabilities

OmniCloud capabilities are features your tenant is permitted to use. Pilot
access can differ between tenants. The documentation uses feature names rather
than internal authorization-role strings.

| Feature | Pilot maturity | How you use it |
| --- | --- | --- |
| Workload runs | Available | Submit and observe jobs or services with `cc-cli`. Run records are retained for seven days. |
| Image builds and registry | Available; validated | Build from live stored source and use the tenant-qualified image in a workload. Do not change source during a build. |
| Storage | Available; default-volume workflow validated | Exchange files through `default` or named volumes; explicitly mount named volumes in workloads. Requested NFS capacity is not a hard byte cap or actual usage. |
| Storage management (`storage.manage`) | Available; human-only | Create/delete customer-owned volumes, independently of listing, upload, and download permissions. Deletion is asynchronous and permanent, without platform backups or recovery. |
| AI inference | CLI validated | List models and use chat through `cc-cli`; workload API integration still requires validation. |
| GPU workloads | Validation pending | A runnable request example is published, but usable GPU execution still requires flatsat validation. |
| Imaging | Single-tenant experimental | A complete flatsat example is available for synthetic capture and best-effort callback; multi-tenant use is prohibited. |
| Historical telemetry | Experimental; example validated | A finite workload queries retained metrics and logs for analysis, never current control. |
| Relay downlink | Not available pending validation | Tenant isolation and session correctness must be validated before customer use. |
| Full-pipeline imaging CONOPS | Advanced single-tenant experiment | Composes imaging, GPU segmentation, a capture-window record, AI inference, and relay downlink. Current end-to-end validation is pending. |

“Validation pending” means the documented workflow has not yet passed its
required flatsat test. “Not available pending validation” means you must not
call the interface. “Single-tenant experimental” permits only the isolated
flatsat workflow described in its guide. “Experimental” means the interface can
change and has user-visible limitations.

The [full-pipeline imaging CONOPS](../examples/conops-imaging/README.md) is an
explicit exception to relay downlink's general availability status. Run it only
when approved for an isolated single-tenant flatsat test; its result does not
establish a supported multi-tenant contract.

Workload machine identities cannot manage volumes. Storage listing covers
list/get/summary, while upload and download remain separate permissions.
Management does not grant any of those permissions. `default`, external
volumes, active Pod use, and current Workload Definition references are protected
from deletion; transfers can be interrupted by accepted deletion. See
[Storage](storage.md) for lifecycle and capacity accounting details.

If a required feature is unavailable, do not create another idempotency key or
resubmit the workload repeatedly. Keep the resource ID and error details, then
contact [software@dphispace.com](mailto:software@dphispace.com).
