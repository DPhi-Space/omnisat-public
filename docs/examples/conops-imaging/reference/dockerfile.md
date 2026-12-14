# CONOPS imaging Dockerfile

Generated from `docs/examples/conops-imaging/Dockerfile`. Do not edit directly.

[Full-pipeline imaging CONOPS](../README.md)

```dockerfile
FROM registry.dphi.space/base/pytorch:25.08-py3

# The platform supplies the Python package index in the build environment.
ARG ULTRALYTICS_PACKAGE=ultralytics==8.3.200
ARG OPENCV_PACKAGE=opencv-python-headless==4.11.0.86

USER root
RUN python -m venv --system-site-packages /opt/conops-venv
ENV PATH="/opt/conops-venv/bin:${PATH}"
ENV YOLO_CONFIG_DIR=/tmp/ultralytics
ENV MPLCONFIGDIR=/tmp/matplotlib

# Preserve the platform's Torch, torchvision and NumPy versions during resolution.
# Adapt the pinned Ultralytics wheel to declare the actual headless cv2 provider.
# wheel pack regenerates RECORD after the metadata edit.
RUN <<'SH'
set -eu
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
python - <<'PYTHON' > "$scratch/base-constraints.txt"
from importlib.metadata import version

for package in ("torch", "torchvision", "numpy"):
    print(f"{package}=={version(package)}")
PYTHON
python -m pip install --isolated --no-cache-dir --target "$scratch/tools" wheel==0.45.1
python -m pip download --isolated --no-cache-dir --only-binary=:all: --no-deps \
    --dest "$scratch" "$ULTRALYTICS_PACKAGE"
PYTHONPATH="$scratch/tools" python -m wheel unpack "$scratch"/ultralytics-*.whl --dest "$scratch"
python - "$scratch" <<'PYTHON'
import re
import sys
from pathlib import Path

metadata, = Path(sys.argv[1]).glob("ultralytics-*/*.dist-info/METADATA")
content, count = re.subn(
    r"(?m)^Requires-Dist: opencv-python(?=[^a-zA-Z0-9_.-]|$)",
    "Requires-Dist: opencv-python-headless",
    metadata.read_text(),
)
if count != 1:
    raise SystemExit(f"Expected one Ultralytics OpenCV requirement, found {count}")
metadata.write_text(content)
PYTHON
mkdir "$scratch/patched"
PYTHONPATH="$scratch/tools" python -m wheel pack "$scratch"/ultralytics-*/ --dest-dir "$scratch/patched"
python -m pip install --isolated --no-cache-dir --constraint "$scratch/base-constraints.txt" \
    "$scratch"/patched/ultralytics-*.whl "$OPENCV_PACKAGE"
SH

WORKDIR /app

# Both paths are relative to the build context, which is the `conops-imaging/` directory
# IN THE TENANT'S VOLUME (see image-build.yaml `contextPath`), not this source directory
# on the tenant volume rather than its root.
COPY conops_imaging.py /app/conops_imaging.py
COPY mobile_sam.pt /app/mobile_sam.pt

USER 1000
RUN python -m pip check
RUN python - <<'PYTHON'
from importlib.metadata import version
from pathlib import Path
import sys

import cv2
import numpy
import torch
import torchvision
from ultralytics import SAM

for module in (torch, torchvision, numpy):
    if Path(module.__file__).resolve().is_relative_to(Path(sys.prefix)):
        raise SystemExit(f"venv shadowed the base image package {module.__name__}")

frame = numpy.zeros((2, 2, 3), dtype=numpy.uint8)
encoded, png = cv2.imencode(".png", frame)
if not encoded or not numpy.array_equal(cv2.imdecode(png, cv2.IMREAD_COLOR), frame):
    raise SystemExit("Headless OpenCV PNG round trip failed")
torch.from_numpy(numpy.zeros((2, 2), dtype=numpy.float32))

for package in ("torch", "torchvision", "numpy", "opencv-python-headless", "ultralytics"):
    print(f"{package}=={version(package)}")
PYTHON
CMD ["python", "/app/conops_imaging.py"]
```
