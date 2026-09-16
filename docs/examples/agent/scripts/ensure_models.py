"""Download requested Hugging Face models only when absent from the local cache."""

import os
import sys

from huggingface_hub import snapshot_download
from huggingface_hub.errors import LocalEntryNotFoundError


def ensure_model(model: str) -> None:
    if os.path.exists(model):
        print(f"Model path already exists: {model}")
        return

    try:
        snapshot_download(repo_id=model, local_files_only=True)
        print(f"Model already cached: {model}")
    except LocalEntryNotFoundError:
        print(f"Model is not cached; downloading: {model}")
        snapshot_download(repo_id=model)
        print(f"Model downloaded: {model}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("Usage: ensure_models.py MODEL [MODEL ...]")
    for requested_model in dict.fromkeys(sys.argv[1:]):
        ensure_model(requested_model)
