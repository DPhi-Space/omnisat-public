# Storage

OmniCloud storage lets your workstation, image builder, and workloads exchange
files. Storage is organized into named **volumes**. Pilot tenants receive a
`default` volume, automatically provisioned and protected from deletion.
Workloads that omit mounts see it at `/data`; an empty list opts out of storage.
Explicit mounts select up to four `{volume, path}` pairs and do not implicitly
add default. See [mount rules](../reference/workload-manifest.md#mount-fields).

:::danger
The flatsat is a **volatile test environment**. Keep independent copies of
important data and retrieve results promptly. See [Space environment and
simulation](space-environment.md).
:::

```mermaid
flowchart LR
    L[Your workstation] <-->|uplink/downlink| V[default volume]
    V -->|build context| B[Image builder]
    V <-->|/data| W[Workload]
```

Use these interactive commands:

```text
dphi> storage create results 1Gi
dphi> storage get results
dphi> storage list --limit 10
dphi> storage list --limit 10 --cursor YOUR_NEXT_CURSOR
dphi> storage summary
dphi> storage files default
dphi> storage uplink default ./input.txt inputs/input.txt
dphi> storage downlink default results/output.txt ./output.txt
```

The local paths may be absolute or use `~`. Remote paths are always relative
to the selected volume and cannot contain `..`. `storage uplink` uploads one
file. `storage downlink` downloads one file and replaces the local destination
atomically only after a successful transfer.

## Lifecycle and capacity

The default volume currently requests 5 GiB. Create named volumes with
`storage create NAME SIZE`, using a storage quantity such as `1Gi` and the
admission limits returned by `storage summary`. Provisioning is asynchronous;
creation is not a readiness guarantee. Observe with `storage get NAME`.
`phase: Bound` describes the claim, while `accessPhase` can still be `Pending`,
`Failed`, or `Ready` for file access.

Requested capacity is **not a hard byte cap** and does not measure actual file
usage. `requestedSize` and reported `capacity` are not disk-usage meters.
The summary's `activeRequested` and `activeVolumeCount` exclude terminating
volumes. `quotaUsed` includes requested capacity of terminating volumes until
they are removed; `terminatingVolumeCount` reports that count separately.
Deleting a volume does not immediately free quota. Uploads have a separate
5 GiB per-file limit.

## Safe deletion

```text
dphi> storage delete results --yes
```

**Deletion is permanent. There are no platform backups or recovery. Deletion
may interrupt ongoing upload or download transfers.** Download an independent
copy of important files before deleting a volume.

Without `--yes`, the CLI asks for interactive confirmation and refuses deletion
in non-interactive mode. `--yes` bypasses only confirmation. Deletion is accepted
asynchronously, not completed when the command returns. Observe with `get` and
`list` until the volume is absent; there is no storage wait, resize, or
force-delete operation.

Only customer-owned volumes can be deleted. The `default` volume and externally
owned volumes are protected. Running workloads that reference the volume, and
references in current saved Workload Definitions, also block deletion. Cancel
affected runs, wait for them to stop, and update definitions to remove their
references before retrying. A stopped run alone does not remove a saved
definition's reference.

## Access

Storage management allow users to create and delete volumes.
Workload machine identities cannot use it. Storage listing (including
get and summary), upload, and download permissions are independent of management
and of each other. A mounted volume does not grant those API permissions.
See the [capability matrix](../reference/capability-matrix.md) and
[named mount walkthrough](../examples/workloads/storage/README.md).

Storage artifacts do not share the seven-day Workload Run record retention
rule. Their exact retention is part of the pilot operating agreement; do not
use storage as your only long-term copy of important results.
