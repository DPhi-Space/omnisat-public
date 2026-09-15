from pathlib import Path

message = "artifact built and run by OmniCloud\n"
output = Path("/data/results/build-demo.txt")
output.parent.mkdir(parents=True, exist_ok=True)
output.write_text(message)
print(message, end="")
print(f"wrote {output}")
