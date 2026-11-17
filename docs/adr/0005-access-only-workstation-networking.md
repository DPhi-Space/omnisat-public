# WARP provides OmniCloud access only

Customers and staff use WARP to reach OmniCloud, while retaining their existing
DNS and unrelated network paths. Use Traffic only mode and narrow IP routes,
with normal DNS publishing the ground private address instead of installer-added
hosts entries. We accept loss of Cloudflare DNS filtering and domain-based split
tunneling because this installation does not own workstation network protection.

Private hostname routing would hide the ground private address but depends on
Cloudflare DNS, complicating coexistence with unknown customer internal domains.
A public HTTPS endpoint was explicitly ruled out. Private-address overlaps remain
possible: warn and require explicit continuation. DNS failures stop setup rather
than installing a hosts workaround. Preserve administrator-owned configuration.

The installer checks this contract; the DNS record and centrally managed device
profiles must be rolled out separately. See the operator rollout guide.
