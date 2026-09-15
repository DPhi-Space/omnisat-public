# Historical telemetry example

**Pilot status: experimental; flatsat validation pending.**

This finite workload queries one historical battery measurement and recent
Customer Controller logs. It writes the unmodified API responses and query
strings to `/data/results/telemetry-query.json`.

From the repository root, upload the application before starting `cc-cli`:

```bash
cc-cli YOUR_USERNAME YOUR_TENANT_ID storage uplink default \
  docs/examples/telemetry/query.py examples/telemetry/query.py
```

Alternatively, upload it from an existing interactive session:

```text
cc-cli> storage uplink default docs/examples/telemetry/query.py examples/telemetry/query.py
```

Submit and observe the workload:

```text
cc-cli> run create docs/examples/telemetry/workload.yaml --idempotency-key telemetry-query-001
cc-cli> run wait YOUR_RUN_ID
cc-cli> run logs YOUR_RUN_ID --component-name telemetry-query
```

After the run reaches `Succeeded`, retrieve the result:

```text
cc-cli> storage downlink default results/telemetry-query.json ./telemetry-query.json
```

An empty metric or log result is valid. It means no matching historical data
was retained for the query time rather than that the workload failed.
