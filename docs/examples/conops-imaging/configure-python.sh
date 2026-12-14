#!/bin/sh
set -eu

if [ "${1:-}" = check ]; then
    python -m pip check
    exec python - <<'PYTHON'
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
fi

python -m venv --system-site-packages /opt/conops-venv
hash -r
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
