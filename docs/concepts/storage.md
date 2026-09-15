# Storage

OmniCloud storage lets your workstation, image builder, and workloads exchange
files. Storage is organized into named **volumes**. Pilot tenants receive a
`default` volume, and every workload component sees that volume at `/data`.

```mermaid
flowchart LR
    L[Your workstation] <-->|cc-cli uplink/downlink| V[default volume]
    V -->|build context| B[Image builder]
    V <-->|/data| W[Workload]
```

Use these interactive commands:

```text
cc-cli> storage list
cc-cli> storage files default
cc-cli> storage uplink default ./input.txt inputs/input.txt
cc-cli> storage downlink default results/output.txt ./output.txt
```

The local paths may be absolute or use `~`. Remote paths are always relative
to the selected volume and cannot contain `..`. `storage uplink` uploads one
file. `storage downlink` downloads one file and replaces the local destination
atomically only after a successful transfer.

The default volume currently requests 5 GiB of capacity. Uploads are limited to
5 GiB, and no customer-facing delete command is available for now. Contact
[software@dphispace.com](mailto:software@dphispace.com) if you need files
removed or storage capacity reviewed.

Storage artifacts do not share the seven-day Workload Run record retention
rule. Their exact retention is part of the pilot operating agreement; do not
use storage as your only long-term copy of important results.
