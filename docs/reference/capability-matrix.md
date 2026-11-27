# Feature availability

Pilot access is expressed here with user-facing feature names. Internal
authorization-role strings are intentionally not part of the customer
interface.

| Feature | Needed for | Pilot status |
| --- | --- | --- |
| Workload management | Create definitions; start, observe, log, and cancel runs | Available |
| Interactive terminal access | Open a terminal in a running component | Requires a separate terminal-access grant; direct CLI only, unavailable through the service |
| Billing Reader | Read plan, usage, and statements | Requires Billing Reader access |
| Usage Control | Read resource admission control status | Requires the corresponding Usage Control permission |
| Image builds | Build a tenant registry image from files in storage | Available |
| Registry browsing | List image tags and confirmed digests | Available |
| Storage listing | List/get tenant volumes and read requested-capacity summary | Available |
| Storage management (`storage.manage`) | Human-only create/delete of customer-owned volumes | Available; independent of listing, uplink, and downlink |
| Storage uplink | Uplink build inputs and workload data | Available |
| Storage downlink | List and retrieve workload results | Available |
| LLM inference | List models and invoke chat inference | Single-request workload example validated on Thor Stable in DEV |
| GPU workloads | Request GPU capacity for a workload component | Runnable example published; execution validation pending |
| Imaging | Submit Capture Requests, poll status, and download TIFF products | Test environment example available; concurrent multi-tenant validation pending |
| Current orbital state | Read simulator position, velocity and ground location through GSM | CLI and ground support; requires upgraded GSM with ground authentication |
| Historical telemetry | Query retained metrics and logs | Experimental workload example validated on the OmniCloud test environment |
| Full-pipeline imaging CONOPS | Compose imaging, GPU processing, a capture-window record, inference, and stored results | Advanced test environment example; current validation pending |

Storage management is not granted to workload machine identities. It does not
imply Storage listing, uplink, or downlink access, nor do those features imply
management. Workload mounts do not grant API permissions. See
[Storage](../concepts/storage.md) for asynchronous lifecycle, deletion
protections, permanent data-loss warnings, and requested-capacity semantics.

“Available” describes the intended controlled-pilot contract. Examples marked
as release candidates still require a successful test environment validation. If a
feature returns an authorization error, preserve the error and resource ID and contact
[software@dphispace.com](mailto:software@dphispace.com).
