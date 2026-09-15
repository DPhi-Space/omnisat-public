# HTTP API Reference

All customer requests use bearer authentication at `https://api.dphi.space`. The CLI defaults to `/customer-controller` for workload/build/image requests, `/satellite` for storage, and `/vllm` for AI.

| Operation | Method and public path |
| --- | --- |
| Workloads | `GET`, `POST /customer-controller/api/v1/workloads` |
| Definition | `GET`, `PUT /customer-controller/api/v1/workloads/{name}` |
| Start definition | `POST /customer-controller/api/v1/workloads/{name}/run` |
| Runs | `GET /customer-controller/api/v1/workloads/runs` |
| Run detail/logs/cancel | `GET /.../runs/{runId}`, `GET /.../runs/{runId}/logs`, `POST /.../runs/{runId}/cancel` |
| Builds | `GET`, `POST /customer-controller/api/v1/builds` |
| Build detail/logs/cancel | `GET /.../builds/{buildId}`, `GET /.../builds/{buildId}/logs`, `POST /.../builds/{buildId}/cancel` |
| Images | `GET /customer-controller/api/v1/images` |
| Storage volumes | `GET /customer-controller/api/v1/storage/pvcs` |
| Storage files | `GET /satellite/api/v1/files/{volume}`, file `PUT` and `GET` beneath that path |
| AI | OpenAI-compatible `GET /vllm/v1/models`, `POST /vllm/v1/chat/completions` |
| Camera | `POST /camera/api/v1/access`, `POST /camera/api/v1/command`, `GET /camera/api/v1/status` |
| Historical telemetry | `GET /telemetry/api/v1/telemetry/metrics`, range metrics, and logs queries |
| Relay downlink | `POST /downlink/api/v1/downlink_message`, `GET /downlink/api/v1/status` |

Use `Idempotency-Key` on accepting workload and build requests. `202 Accepted` returns an observable resource; it is not completion. Error payloads may contain `detail`, `error_code`, and a correlation ID. Preserve these values when requesting support.

The workload, image, storage, and AI operations are available through `cc-cli`. Camera, telemetry, and relay-downlink APIs are advanced integration surfaces for workload code. Historical telemetry requires `telemetry.read`; it describes the past and must not drive current spacecraft control. A downlink session's completion is inferred tracking, not proof of physical delivery.

This is a customer API reference. Tenant provisioning, capability administration, and administrative authentication are intentionally absent.
