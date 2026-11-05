# OmniCloud platform root CA

`omnicloud-platform-root-ca.crt` is the public root CA certificate for the
`thor-devkit-stable` environment, including `ground-stable.dphi.space`. It is
not a secret and contains no private key. Other environments may use different
CAs; use the trust instructions supplied for your endpoint.

Verify the certificate's SHA-256 fingerprint before trusting it:

```bash
openssl x509 -in certs/omnicloud-platform-root-ca.crt -noout -fingerprint -sha256
```

The command must return the value in
[`omnicloud-platform-root-ca.sha256`](omnicloud-platform-root-ca.sha256). Obtain
that fingerprint independently through the channel supplied during pilot
onboarding before your first installation. Contact `software@dphispace.com` if
the values differ.

During a platform CA rotation, install every root certificate marked active by
OmniCloud. Do not remove an existing root until the support team confirms the
rotation is complete.
