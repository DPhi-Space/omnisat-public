# Feature availability

Pilot access is expressed here with user-facing feature names. Internal
authorization-role strings are intentionally not part of the customer
interface.

| Feature | Needed for | Pilot status |
| --- | --- | --- |
| Workload management | Create definitions; start, observe, log, and cancel runs | Available |
| Image builds | Build a tenant registry image from files in storage | Available |
| Registry browsing | List image tags and confirmed digests | Available |
| Storage listing | Discover storage volumes assigned to the tenant | Available |
| Storage upload | Upload build inputs and workload data | Available |
| Storage download | List and retrieve workload results | Available |
| AI inference | List models and invoke chat inference | Available through `cc-cli`; workload integration pending |
| GPU workloads | Request GPU capacity for a workload component | Runnable example published; execution validation pending |
| Imaging | Plan access, request capture, and observe camera state | Single-tenant flatsat example available; multi-tenant use prohibited |
| Historical telemetry | Query retained metrics and logs | Experimental workload example validated on the flatsat |
| Relay downlink | Submit and observe a relay message session | Not available pending tenant-isolation and correctness validation |
| Full-pipeline imaging CONOPS | Compose imaging, GPU processing, telemetry, inference, and relay downlink | Advanced single-tenant flatsat exception; current validation pending |

“Available” describes the intended controlled-pilot contract. Examples marked
as release candidates still require a successful flatsat validation. If a
feature returns an authorization error, preserve the error and resource ID and contact
[software@dphispace.com](mailto:software@dphispace.com).
