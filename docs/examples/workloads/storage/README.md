# Named storage mounts

**Pilot status: reference example; execution validation pending.**

`named-mounts.yaml` has two jobs sharing one named volume at `/pvc/results`.
The writer creates `/pvc/results/artifact.txt`; the reader sees the same file
at that path. Each explicit entry contains only `volume`; the platform derives
the path. Both jobs also keep the implicit `default` volume at `/data`, which
is always mounted and must not be listed explicitly.
The [build-storage example](../../build-storage/README.md) deliberately
omits `mounts` and uses only that default volume.

## Create and inspect

Run from the repository root in an interactive `cc-cli` session. Creating and
deleting require human-only Storage management (`storage.manage`); list/get/
summary, uplink, and downlink require their independent permissions.

```text
cc-cli> storage summary
cc-cli> storage create results 1Gi
cc-cli> storage get results
cc-cli> storage list --limit 10
cc-cli> storage list --limit 10 --cursor YOUR_NEXT_CURSOR
```

Use a fresh `results` volume for this example so an old artifact cannot satisfy
the reader. Creation is asynchronous. Check provisioning before submitting;
`Bound` can still have `accessPhase` `Pending`, `Failed`, or `Ready`. Wait for
`Ready` before file transfers. Requested NFS capacity is not a hard byte cap or
actual file use. Summary active totals/counts exclude terminating volumes,
while quota usage retains their requested capacity until removal.

## Run and retrieve

```text
cc-cli> workload create named-mount-demo docs/examples/workloads/storage/named-mounts.yaml --idempotency-key named-mount-demo-v1
cc-cli> workload get named-mount-demo
cc-cli> run wait YOUR_RUN_ID
cc-cli> run logs YOUR_RUN_ID --component-name mount-reader
cc-cli> storage downlink results artifact.txt ./named-artifact.txt
```

`workload create` starts the first run. Human-readable `workload get` displays
the component mounts. Keep the returned Run ID and use a distinct idempotency
key for each intentional submission. The reader waits up to 30 seconds;
inspect both jobs' logs if the run fails. Remote download paths are relative
to the volume, not the workload's mount path.

## Clean up safely

Only customer-owned volumes are deletable; `default` and external volumes are
protected. Active Pods and references in current Workload Definitions block
deletion. After the run finishes and Pods are cleaned up, replace this saved
definition with the minimal example (no named mounts) to release its reference without
starting another run:

```text
cc-cli> workload update named-mount-demo docs/examples/minimal-workload.yaml
cc-cli> storage delete results --yes
cc-cli> storage get results
cc-cli> storage list --limit 10
cc-cli> storage summary
```

**Deletion permanently removes files, without platform backups or recovery,
and may interrupt file transfers.** Keep the downloaded copy first. Without
`--yes`, deletion asks for interactive confirmation; non-interactive calls
without `--yes` are refused. The flag cannot bypass server protections.
Acceptance is not completed deletion: observe until the volume is absent and
quota is released. There is no storage wait, resize, or force-delete command.

See [Storage](../../../concepts/storage.md) and the
[mount reference](../../../reference/workload-manifest.md#mount-fields) for
the full rules: up to five additional read-write named mounts, unique volumes
per component, and fixed `/pvc/<volume-name>` paths. Custom paths and explicit
`default` entries are prohibited. Sharing a volume across different components
is allowed; the implicit default always remains at `/data`.
