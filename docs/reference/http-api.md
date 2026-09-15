# HTTP API reference

Use `cc-cli` for workstation operations. Use HTTP APIs from a workload when a
capability has no CLI command or must participate directly in your application.
See [Call OmniCloud APIs from a workload](../guides/workload-api.md) for the
supported authentication pattern.

All customer-facing calls use `https://api.dphi.space` and bearer
authentication. These OpenAPI documents are generated from current service
code and filtered to approved customer routes:

- [Workloads, builds, images, and storage volumes](pathname:///openapi/customer-controller.json)
- [Storage file transfer](pathname:///openapi/storage.json)
- [Historical telemetry](pathname:///openapi/telemetry.json)

Regenerate them from adjacent `omnisat-public` and `omnicloud-services`
checkouts with `npm run api:generate`. Imaging and relay downlink are excluded
until their tenant isolation and customer contracts pass validation.

## Customer route map

| Purpose | Method and public path |
| --- | --- |
| Definitions | `GET, POST /customer-controller/api/v1/workloads` |
| One definition | `GET, PUT /customer-controller/api/v1/workloads/{name}` |
| Start a definition | `POST /customer-controller/api/v1/workloads/{name}/run` |
| Runs | `GET /customer-controller/api/v1/workloads/runs` |
| Run detail | `GET /customer-controller/api/v1/workloads/runs/{runId}` |
| Run logs | `GET /customer-controller/api/v1/workloads/runs/{runId}/logs` |
| Cancel run | `POST /customer-controller/api/v1/workloads/runs/{runId}/cancel` |
| Builds | `GET, POST /customer-controller/api/v1/builds` |
| Build detail | `GET /customer-controller/api/v1/builds/{buildId}` |
| Build logs | `GET /customer-controller/api/v1/builds/{buildId}/logs` |
| Cancel build | `POST /customer-controller/api/v1/builds/{buildId}/cancel` |
| Images | `GET /customer-controller/api/v1/images` |
| Storage volumes | `GET /customer-controller/api/v1/storage/pvcs` |
| List files | `GET /satellite/api/v1/files/{volume}` |
| Download file | `GET /satellite/api/v1/files/{volume}/{relativePath}` |
| Upload file | `PUT /satellite/api/v1/files/{volume}/{relativePath}` |
| Telemetry | `GET /telemetry/api/v1/telemetry/...` |

AI uses the OpenAI-compatible routes `GET /vllm/v1/models` and
`POST /vllm/v1/chat/completions`; use `cc-cli ai` until its public API contract
is validated.

Imaging and relay-downlink routes are intentionally omitted until their tenant
isolation and customer contracts pass validation.

## Common behavior

Supply `Idempotency-Key` on requests that create workload runs or image builds.
It must be 1–128 printable non-space ASCII characters. Reusing a key for a
different request returns `409`.

`202 Accepted` returns an observable resource; it never means execution or
delivery completed. Error responses can include `detail`, `error_code`, and a
correlation ID. Preserve them when contacting support.

Account provisioning, feature administration, cluster administration, and
administrative authentication are intentionally outside this customer API.
