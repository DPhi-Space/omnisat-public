# Historical telemetry example

See rendered [uplink](../../reference/cli-output.md#uplink-result),
[acceptance](../../reference/cli-output.md#run-acceptance),
[wait](../../reference/cli-output.md#wait-result),
[program-log](../../reference/cli-output.md#program-logs), and
[downlink](../../reference/cli-output.md#downlink-result) examples for the CLI
wrappers used below. Historical API result data remains in the downlinked file.

This job queries spacecraft roll over the last two minutes at five-second
steps and Customer Controller logs over the last 15 minutes. Both ranges use
wall-clock UTC. The job saves the API responses, queries and time bounds to
`/data/results/telemetry-query.json`.

Use a Tenant account with DEV access, permission to uplink and downlink files
on `default`, and permission to submit Workload Runs. The workload identity
needs `telemetry.read`. The roll query can return public spacecraft samples.
The log query can return only Customer Controller entries for your Tenant.

The commands below target Thor Stable by default. For another destination,
add `--spacecraft NAME` and, for a profile supplied by your operator,
`--trusted-profiles PATH` before `--dev` on every launch.
[Check the spacecraft](../../getting-started.md#check-the-spacecraft) before uploading.

From the repository root, uplink the application. If the CLI shows a device
code, open the verification URL and complete the browser sign-in described in
[Getting started](../../getting-started.md#install-and-sign-in).

```bash
./run.sh --dev storage uplink default \
  docs/examples/telemetry/query.py examples/telemetry/query.py
```

For the remaining steps, open an interactive session with `./run.sh --dev`.
You can also use that session to uplink the application instead of the one-shot
command above.

```text
dphi> storage uplink default docs/examples/telemetry/query.py examples/telemetry/query.py
```

Wait for upload confirmation before submitting the workload. If you ran an
earlier version, upload the new script and choose a fresh Run key.

```text
dphi> run create docs/examples/telemetry/workload.yaml --idempotency-key telemetry-query-001
dphi> run wait YOUR_RUN_ID
dphi> run logs YOUR_RUN_ID --component-name telemetry-query
```

After the run reaches `Succeeded`, retrieve the result:

```text
dphi> storage downlink default results/telemetry-query.json ./telemetry-query.json
```

Read the roll samples in each `metrics.data.result` series under `values`
as timestamp and value pairs. Older versions of the example queried battery
percentage, which is outside the customer metric set, and returned an instant
result with a single `value`.

An empty metric or log result is valid. History can lag by tens of seconds.
If the simulator has just started, try again later with a new Run key. A
successful Run confirms that the job saved the responses, even if both are empty.
