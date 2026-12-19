# Updating an earlier pilot setup

If you used the earlier pilot launcher, follow [Getting started](../getting-started.md#install-and-sign-in)
to install the current client and sign in through your browser. Use the spacecraft
assigned during onboarding. Your sign-in supplies the Tenant identity. Keep
passwords and verification codes out of commands and support logs.

Before using REAL station transfers, check the
[required client revision](image-builds-storage.md#real-file-transfers) with
your operator. Older clients can wait indefinitely before uploading.

- Check [queue controls](../reference/omnicloud-cli.md#concurrent-operation-queues) and wait for
  each upload to finish before starting work that needs the file.
- Use [orbit and link observations](telemetry.md) to distinguish a predicted
  pass from an available link.
- If a transfer outcome is unknown, check the affected files before resuming.
  See [transfer recovery](image-builds-storage.md#real-file-transfers).

Keep independent copies of inputs and results. For help, record the client
revision, operation ID, mode, wall-clock UTC, simulation time and error message.
Keep tokens, transfer receipts and file contents private.
