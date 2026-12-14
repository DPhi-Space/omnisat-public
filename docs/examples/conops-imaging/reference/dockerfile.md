# CONOPS imaging Dockerfile

Generated from `docs/examples/conops-imaging/Dockerfile`. Do not edit directly.

[Full-pipeline imaging CONOPS](../README.md)

```dockerfile
FROM registry.dphi.space/base/pytorch:25.08-py3

# The platform supplies the Python package index in the build environment.
ARG ULTRALYTICS_PACKAGE=ultralytics==8.3.200
ARG OPENCV_PACKAGE=opencv-python-headless==4.11.0.86

USER root
ENV PATH="/opt/conops-venv/bin:${PATH}"
ENV YOLO_CONFIG_DIR=/tmp/ultralytics
ENV MPLCONFIGDIR=/tmp/matplotlib

WORKDIR /app

# Both paths are relative to the build context, which is the `conops-imaging/` directory
# IN THE TENANT'S VOLUME (see image-build.yaml `contextPath`), not this source directory
# on the tenant volume rather than its root.
COPY configure-python.sh /app/configure-python.sh
# Preserve the platform's Torch, torchvision and NumPy, and adapt Ultralytics
# to require the installed headless OpenCV distribution.
RUN sh /app/configure-python.sh
COPY conops_imaging.py /app/conops_imaging.py
COPY mobile_sam.pt /app/mobile_sam.pt

USER 1000
RUN sh /app/configure-python.sh check
CMD ["python", "/app/conops_imaging.py"]
```
