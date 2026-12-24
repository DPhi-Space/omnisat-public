import os
from pathlib import Path


def copy_message(data: Path) -> None:
    directory = Path(os.environ["DEMO_DIR"])
    if directory.is_absolute() or ".." in directory.parts or directory == Path("."):
        raise ValueError("DEMO_DIR must be a relative directory under /data")

    root = data / directory
    message = (root / "inputs/message.txt").read_bytes()
    output = root / "results/build-demo.txt"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(message)
    print(f"wrote {output}")


if __name__ == "__main__":
    copy_message(Path("/data"))
