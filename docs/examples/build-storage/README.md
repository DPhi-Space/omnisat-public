# Build and storage example

Compare the rendered [build acceptance](../../reference/cli-output.md#build-acceptance),
[published image](../../reference/cli-output.md#published-build),
[file tree](../../reference/cli-output.md#stored-files), and
[downlink result](../../reference/cli-output.md#downlink-result) examples while
following this workflow.

This directory contains the files used by
[Build an image and retrieve an artifact](../../guides/image-builds-storage.md):

- `Dockerfile` builds from the pilot-approved PyTorch base image.
- `app.py` copies `inputs/message.txt` to `results/build-demo.txt` under
  `/data/` in the directory selected by `DEMO_DIR`.
- `image-build.yaml` describes the storage paths and registry destination.
- `workload.yaml` sets `DEMO_DIR` and shows an example image pinned by digest.

Choose a fresh identifier before uploading. Replace `7f3a91bc` in both YAML
files and in the walkthrough commands. A one-shot DEV uplink can silently
replace a file at the same remote path. Keep `source/`, `inputs/` and
`results/` together under your new `build-demo/IDENTIFIER/` directory.

The build destination `demo/hello` is tenant-relative. From the successful
build's `image`, remove the trailing `:v1` and append `@` and the full
`digest` (including `sha256:`). Replace the example workload image with
that value.

`workload.yaml` deliberately omits `mounts`: the tenant's `default` volume stays
at `/data`. For explicit named mounts and lifecycle commands, see the
[named storage mount example](../workloads/storage/README.md). Requested
capacity is not a hard byte cap or actual file usage. Named-volume deletion is
asynchronous and permanent, without platform backups or recovery, and can
interrupt transfers; the `default` volume is protected from deletion.

Follow the linked guide from the repository root. The example is not submitted
automatically and contains no credentials.

## Optional DEV check for remote replacement

This check intentionally replaces one disposable file. Check your
signed-in Tenant and spacecraft first. Use an authorized DEV session and
the existing `default` volume. DEV and REAL can share storage.
Run the following commands in the same local shell, outside the interactive CLI.

```bash
scratch=$(mktemp -d)
probe=$(openssl rand -hex 8)
remote="build-demo/check-${probe:?}/message.txt"
printf 'Probe path: %s\n' "$remote"
omnicloud-cli --dev storage files default "$remote"
```

Continue only if the lookup reports HTTP 404 with `Path not found` for that
exact path and you have a fresh local directory. If the file exists, start
over with a new identifier. Stop on any other error.

```bash
(
  set -eu
  cd "${scratch:?}"
  mkdir transfers
  cd transfers
  printf 'first payload\n' > a.txt
  printf 'second payload\n' > b.txt
  for name in a b; do
    omnicloud-cli --dev storage uplink default "$name.txt" "${remote:?}"
    omnicloud-cli --dev storage downlink default "$remote" "$name.download"
    sha256sum "$name.txt" "$name.download"
    cmp "$name.txt" "$name.download"
  done
  echo "Both downloads matched their respective inputs."
)
```

Each pair should have identical hashes, with a different hash for the second
pair. Both one-shot DEV uploads succeeded without a prompt in the observed
test. If a transfer's outcome is uncertain, stop and inspect the remote file
before deciding whether to retry. The second payload remains at the probe path.
