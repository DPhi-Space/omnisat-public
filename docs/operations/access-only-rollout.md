# Roll out access-only workstation networking

## Prerequisites and order

1. Record the current DNS and device-profile settings privately for rollback.
2. In the authoritative `dphispace.com` DNS zone, create or verify the DNS-only
   (unproxied) A record `ground.dphispace.com` → `192.168.50.250`. Preserve
   unrelated records; review conflicting records rather than replacing them.
   Do not add a proxied public application route or publish a public HTTPS endpoint.
3. Verify through the pilot workstation's configured resolver, without a hosts
   override: `dig +short ground.dphispace.com A`. The only address must be
   `192.168.50.250`. A public record with a private address may be rejected by
   corporate DNS or DNS rebinding protection; escalate rather than adding hosts.
4. Apply Traffic only mode to a pilot device profile, preserving the ground
   `192.168.50.250/32` IP route, necessary Cloudflare client infrastructure routes,
   enrollment restrictions and network authorization policies. Do not capture
   entire private ranges. Domain-based split tunneling and Local Domain Fallback
   do not operate in this mode. Review any existing reliance on those features.
5. Review local MDM settings too: these can override the central service mode.
   Legacy headless setups pinned `service_mode=warp`; have an administrator remove
   that override so central policy takes effect. Setup does not overwrite it.
6. Complete the pilot acceptance checks below. Then update every applicable
   customer and staff profile, including the default profile where applicable.
   Preserve profile matching and policy order; verify effective settings on devices.
7. Distribute the new setup revision. Existing clients receive central policy
   independently of rerunning setup; legacy hosts cleanup happens on a rerun.

Do not run the membership sync as a substitute for this change: its existing
contract preserves other profile settings. DNS administration also requires zone
DNS Write permission, separate from account Zero Trust profile permissions.

## Acceptance

With WARP connected, verify `warp-cli settings` reports `Mode: TunnelOnly`.
Verify the actual route list is limited as intended; an installer mode check is
not an audit of account-wide routing or firewall rules.

Verify `docmost.int.dphispace.com` still resolves through office DNS and serves
valid HTTPS. Check an unrelated website and existing local/VPN connectivity.
Run setup without a ground hosts override; require TLS-verified ground
`/health/ready` and an authenticated CLI operation. Confirm unrelated private
Cloudflare destinations remain denied. Repeat on Linux, macOS and Ubuntu WSL;
WSL behavior depends on its own resolver and Windows networking configuration.

Test DNS rejection, wrong DNS answers, managed mode mismatch, TLS failure, overlap
warning cancellation and explicit continuation. An overlapping address can still
make a customer's local device unreachable if they choose to continue.

## Rollback

Keep the prior setup revision available until pilot validation succeeds. Restore
recorded profile/DNS settings if necessary and verify effective device state.
Restoring Traffic and DNS mode reintroduces the known internal-DNS risk; inform
affected users. Retain the approved DNS record where possible so clients migrated
off hosts entries retain resolution. Hosts cleanup requires user approval and
removes only exact unchanged installer-owned entries.

## Confirmed reproduction

On 2026-11-17, `docmost.int.dphispace.com` resolved to `192.168.4.20` and returned
HTTP 200 with verified TLS without WARP. Starting the existing dphispace WARP
registration in Traffic and DNS mode produced NOERROR with no A answer and a
curl name-resolution failure. Direct router DNS (`192.168.10.1`) still answered,
and forced-IP HTTPS still returned 200 with verified TLS. Disconnecting and
stopping WARP restored normal DNS and HTTPS. This proves a DNS-path failure,
not a blocked application IP. Traffic only acceptance remains a deployment check.


## Hostname migration status

Target names: `ground.dphispace.com` → stable (`192.168.50.250`), and
`ground-01.dphispace.com` → devkit-01 (`192.168.50.234`). Only stable is routed
through WARP. Both inspected device profiles already use Traffic only mode and
include only stable's IP. The new stable name resolves through office DNS.

The gateways and certificates must be deployed before switching saved client
endpoints. Dedicated OpenBao ground intermediates retain each cluster's existing
root. Let’s Encrypt is deferred. Existing cluster issuers remain unchanged.
Existing clients rerun setup or edit their endpoint explicitly; the old hostname
will not remain as a compatibility alias. DNS-only publishing does not create a
public HTTPS endpoint. Verify authoritative DNS for both new records.

Both dedicated issuers and gateway hostname changes were deployed on 2026-11-17.
Stable is Helm revision 12 and devkit-01 is revision 13. Both pass TLS-verified
readiness under their unchanged existing roots. Stable also passes readiness over
WARP in TunnelOnly mode while office Docmost remains accessible.

Both DNS records are published. Stable resolves to 192.168.50.250 and devkit-01
to 192.168.50.234. At 14:51 Europe/Zurich on 2026-11-17, normal workstation DNS
and TLS-verified HTTPS readiness for ground-01.dphispace.com passed without an
explicit IP override. Authenticated customer CLI acceptance remains pending;
no password was available and no customer credentials were created or changed.
WARP was disconnected and stopped after the test, with boot enablement unchanged.

The cutovers used protected snapshots of the running Helm releases and changed
only Certificate, Gateway and HTTPRoute resources. Unrelated workspace changes
were not deployed. Previous TLS Secrets remain available for rollback.
