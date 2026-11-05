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
| Storage management (`storage.manage`) | Human-only create/delete of customer-owned volumes | Available; independent of listing, upload, and download |
| Storage upload | Upload build inputs and workload data | Available |
| Storage download | List and retrieve workload results | Available |
| AI inference | List models and invoke chat inference | Available through `cc-cli`; workload integration pending |
| GPU workloads | Request GPU capacity for a workload component | Runnable example published; execution validation pending |
| Imaging | Plan access, request capture, and observe camera state | Single-tenant flatsat example available; multi-tenant use prohibited |
| Historical telemetry | Query retained metrics and logs | Experimental workload example validated on the flatsat |
| Relay downlink | Submit and observe a relay message session | Not available pending tenant-isolation and correctness validation |
| Full-pipeline imaging CONOPS | Compose imaging, GPU processing, a capture-window record, inference, and relay downlink | Advanced single-tenant flatsat exception; current validation pending |

Storage management is not granted to workload machine identities. It does not
imply Storage listing, upload, or download access, nor do those features imply
management. Workload mounts do not grant API permissions. See
[Storage](../concepts/storage.md) for asynchronous lifecycle, deletion
protections, permanent data-loss warnings, and requested-capacity semantics.

“Available” describes the intended controlled-pilot contract. Examples marked
as release candidates still require a successful flatsat validation. If a
feature returns an authorization error, preserve the error and resource ID and contact
[software@dphispace.com](mailto:software@dphispace.com).
