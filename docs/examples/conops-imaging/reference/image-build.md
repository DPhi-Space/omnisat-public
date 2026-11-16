# CONOPS imaging build manifest

Generated from `docs/examples/conops-imaging/image-build.yaml`. Do not edit directly.

[Full-pipeline imaging CONOPS](../README.md)

```yaml
# Image Build for the CONOPS imaging example. See README.md beside this file.
# Download the MobileSAM weights, then uplink the three sources:
#   curl --fail --location \
#     --output ./docs/examples/conops-imaging/mobile_sam.pt \
#     https://raw.githubusercontent.com/ChaoningZhang/MobileSAM/f706ad9c4eb7f219c00d9050e46328518ffb65d2/weights/mobile_sam.pt
#   storage uplink default ./docs/examples/conops-imaging/Dockerfile Dockerfile.conops-imaging
#   storage uplink default ./docs/examples/conops-imaging/conops_imaging.py conops-imaging/conops_imaging.py
#   storage uplink default ./docs/examples/conops-imaging/mobile_sam.pt conops-imaging/mobile_sam.pt
#
# Store the Dockerfile at the volume root. Store the Python file and weights in the
# conops-imaging directory used as the build context.
volume: default
dockerfilePath: Dockerfile.conops-imaging
# Send only this directory to the image builder, not the tenant's other stored files.
contextPath: conops-imaging
image:
  repository: conops/imaging
  # Tags may be reused after a successful rebuild. Use a digest in workloads for fixed identity.
  tag: v2
buildArgs:
  DEVPI_SIMPLE_URL: http://devpi.artifacts:3141/root/pypi/+simple/
  # Use a version available from OmniCloud's approved package mirror.
  ULTRALYTICS_PACKAGE: ultralytics
```
