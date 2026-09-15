# Capabilities

Capabilities are tenant entitlements approved outside this client. Request them from your OmniCloud contact before using the associated service.

`ai.inference.invoke` is the default capability expected for AI inference. It authorizes `cc-cli ai models` and `cc-cli ai chat`, plus workload calls to the inference API.

`telemetry.read` is optional. It permits reading historical telemetry when your workload needs to describe or audit an event. It is not required for normal workload lifecycle observation.

An authorization failure is visible as a request error or workload diagnostic. Do not treat a missing optional capability as a reason to repeat an accepted workload request with a new idempotency key.
