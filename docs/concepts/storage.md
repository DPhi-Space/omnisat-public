# Storage

import StorageGet from '../_partials/cli-output/_storage-get.md';
import StorageSummary from '../_partials/cli-output/_storage-summary.md';

OmniCloud storage lets your workstation, image builder, and workloads exchange
files. An **uplink** sends a file from your workstation to test environment storage; a
**downlink** retrieves a file from test environment storage to your workstation.
Storage is organized into named **volumes**. Pilot tenants receive a
`default` volume, automatically provisioned and protected from deletion.
Workloads that omit mounts see it at `/data`; an empty list opts out of storage.
Explicit mounts select up to four `{volume, path}` pairs and do not implicitly
add default. See [mount rules](../reference/workload-manifest.md#mount-fields).

:::danger
The OmniCloud test environment is a **volatile test environment**. Keep independent copies of
important data and retrieve results promptly. See [Space environment and
simulation](space-environment.md).
:::

```mermaid
flowchart LR
    L[Your workstation] -->|uplink| V[Test environment storage volume]
    V -->|downlink| L
    V -->|build context| B[Image builder]
    V <-->|/data| W[Workload]
```

**Diagram in words:** your workstation transfers files to and from a test environment volume.
The image builder reads a build context there, and mounted workloads access it at `/data`.

:::warning Choose a fresh remote path for each Run
A one-shot DEV `storage uplink` can replace an existing remote file without
asking or warning you. REAL overwrite behavior is unverified.
Keep a local copy and use a new directory for each Run. The
[build walkthrough](../guides/image-builds-storage.md#2-uplink-the-build-context)
shows how to choose a directory before you have a Run ID.
:::

Use these interactive commands. The first group illustrates named volume
management. File transfers below use the existing `default` volume.

```text
dphi> storage create results 1Gi
dphi> storage get results
dphi> storage list --limit 10
dphi> storage list --limit 10 --cursor YOUR_NEXT_CURSOR
dphi> storage summary
```

Choose a fresh identifier in place of `7f3a91bc` in both transfers. Inspect
the remote directory before uploading. If it already exists, choose another.

```text
dphi> storage files default build-demo/7f3a91bc
```

Continue only if the lookup reports `Path not found` (HTTP 404). Resolve any
other error before uploading.

```text
dphi> storage uplink default ./input.txt build-demo/7f3a91bc/inputs/input.txt
dphi> queue list uplink
```

After the uplink succeeds, download the file to check it:

```text
dphi> storage downlink default build-demo/7f3a91bc/inputs/input.txt ./input-7f3a91bc.txt
```

The local paths may be absolute or use `~`. Remote paths are always relative
to the selected volume and cannot contain `..`. `storage uplink` uplinks one
file. `storage downlink` downlinks one file and replaces the local destination
atomically only after a successful transfer.

## Lifecycle and capacity

The CLI displays a ready named volume like this:

<StorageGet />

This summary distinguishes active requested capacity from quota that also
includes terminating volumes:

<StorageSummary />

See [volume creation](../reference/cli-output.md#volume-creation) and
[paginated volume listing](../reference/cli-output.md#volume-listing) for the
other lifecycle responses, and [file listings](../reference/cli-output.md#stored-files),
[uplinks](../reference/cli-output.md#uplink-result), and
[downlinks](../reference/cli-output.md#downlink-result) for file-transfer output.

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
Deleting a volume does not immediately free quota. Uplinks have a separate
5 GiB per-file limit.

## Safe deletion

The [deletion output example](../reference/cli-output.md#volume-deletion) shows
asynchronous acceptance rather than completed cleanup.

```text
dphi> storage delete results --yes
```

**Deletion is permanent. There are no platform backups or recovery. Deletion
may interrupt ongoing uplink or downlink transfers.** Downlink an independent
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
get and summary), uplink, and downlink permissions are independent of management
and of each other. A mounted volume does not grant those API permissions.
See the [capability matrix](../reference/capability-matrix.md) and
[named mount walkthrough](../examples/workloads/storage/README.md).

Storage artifacts do not share the seven-day Workload Run record retention
rule. Their exact retention is part of the pilot operating agreement; do not
use storage as your only long-term copy of important results.
