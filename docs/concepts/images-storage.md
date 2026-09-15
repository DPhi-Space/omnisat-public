# Images And Storage

Tenant storage is exposed as named volumes. Use `storage list`, `storage files`, `storage uplink`, and `storage downlink`; paths must be relative and cannot escape the selected volume.

An Image Build reads a specified tenant volume and publishes an image under the tenant registry destination. A successful build reports an immutable digest. Prefer that digest for auditability and change the tag for each rebuilt source version.

`build create` is asynchronous and idempotent. Keep the returned Build ID and idempotency key, then use `build get`, `build logs`, and `build wait`. Build arguments are non-secret strings: never place passwords, tokens, or secret references in a build request.
