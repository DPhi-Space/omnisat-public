# Build And Storage Artifact Workflow

This supported starter template needs a Platform-approved base image before it can be built. The included Dockerfile intentionally contains an explicit placeholder, so it is not runnable as checked in.

After the Platform team supplies an approved base-image reference, replace the placeholder in `Dockerfile`, upload the two source files to the `default` volume, submit the build, wait for its digest, then submit the workload using the tenant-qualified image value returned by the build.

```bash
cc-cli <user> <tenant> storage uplink default docs/examples/build-storage/Dockerfile builds/demo/Dockerfile
cc-cli <user> <tenant> storage uplink default docs/examples/build-storage/app.py builds/demo/app.py
cc-cli <user> <tenant> build create docs/examples/build-storage/image-build.yaml --idempotency-key demo-v1
cc-cli <user> <tenant> build wait <build-id>
cc-cli <user> <tenant> image list --repository demo/hello
```

Copy the returned image reference into `workload.yaml` or use the approved reference supplied by your build result. Change image tags for source changes. The YAML does not contain credentials or secrets.
