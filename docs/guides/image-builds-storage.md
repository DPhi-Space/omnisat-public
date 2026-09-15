# Image Builds And Storage

First inspect the volumes available to your tenant, then upload only the build context you need:

```bash
cc-cli <user> <tenant> storage list
cc-cli <user> <tenant> storage uplink default ./Dockerfile builds/demo/Dockerfile
cc-cli <user> <tenant> storage uplink default ./app.py builds/demo/app.py
cc-cli <user> <tenant> build create docs/examples/build-storage/image-build.yaml \
  --idempotency-key demo-image-v1
```

`contextPath` limits what reaches the builder. Keep every source file your Dockerfile copies inside that path, and keep generated artifacts and unrelated tenant files outside it. Build IDs and logs make a failed build observable; a mutable tag alone does not prove success, while a returned digest does.

Download output only after the producing run has succeeded and the file appears in `storage files`. Downlink writes atomically to the local target path, so an interrupted transfer does not leave the final target partly written.

Do not submit secrets in `buildArgs`, Dockerfiles committed to shared repositories, or CLI arguments. Obtain private dependencies through an approved customer-visible process.
