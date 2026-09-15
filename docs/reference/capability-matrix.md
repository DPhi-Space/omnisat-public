# Capability Matrix

| Capability | Customer use | Required? |
| --- | --- | --- |
| `ai.inference.invoke` | `cc-cli ai` and authenticated inference requests | Default AI entitlement |
| `telemetry.read` | Historical telemetry queries from a customer workload | Optional |

Capabilities are granted by OmniCloud outside this package. `cc-cli` has no entitlement-management command. Workload, run, build, image, and tenant-storage lifecycle operations are customer API functions and are not described as customer-managed capability grants here.
