# Historical telemetry example

See rendered [uplink](../../reference/cli-output.md#uplink-result),
[acceptance](../../reference/cli-output.md#run-acceptance),
[wait](../../reference/cli-output.md#wait-result),
[program-log](../../reference/cli-output.md#program-logs), and
[downlink](../../reference/cli-output.md#downlink-result) examples for the CLI
wrappers used below. Historical API result data remains in the downlinked file.

This finite workload queries one historical battery measurement and Customer
Controller logs from the previous 15 minutes. It writes the unmodified API
responses, query strings, and log time bounds to
`/data/results/telemetry-query.json`.

From the repository root, uplink the application before starting `omnicloud-cli`:

```bash
omnicloud-cli YOUR_USERNAME YOUR_TENANT_ID storage uplink default \
  docs/examples/telemetry/query.py examples/telemetry/query.py
```

Alternatively, uplink it from an existing interactive session:

```text
dphi> storage uplink default docs/examples/telemetry/query.py examples/telemetry/query.py
```

Submit and observe the workload:

```text
dphi> run create docs/examples/telemetry/workload.yaml --idempotency-key telemetry-query-001
dphi> run wait YOUR_RUN_ID
dphi> run logs YOUR_RUN_ID --component-name telemetry-query
```

After the run reaches `Succeeded`, retrieve the result:

```text
dphi> storage downlink default results/telemetry-query.json ./telemetry-query.json
```

An empty metric or log result is valid. It means no matching historical data
was retained for the query time rather than that the workload failed.
