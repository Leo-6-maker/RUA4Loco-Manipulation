"""Read-only line protocol. Serve only hash-checked preflight recordings."""

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "outputs/SYS0"


def checked(path, expected):
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != expected:
        raise ValueError(f"Modified {path.name}")
    return content


def respond(archive, index, message):
    op = message["op"]
    if op == "catalogue":
        return op, {
            key: [
                key[:15],
                "SYS0",
                entry.get("label", "空载开闭" if entry["stage"] == "fingers" else "站立"),
                "",
                key[-8:],
                entry["valid"],
            ]
            for key, entry in index.items()
        }
    key = message["key"]
    record = index[key]
    if op == "review":
        return op, [key, json.loads(checked(archive / (key + ".json"), record["events"]))]
    if op != "load":
        raise ValueError("Read-only")
    data = checked(ROOT / "review" / record["file"] / "frames.jsonl", record["frames"])
    frames = [json.loads(line) for line in data.splitlines()]
    if not frames or any(
        f["model"] != record["hand_model"]
        or len(f["q"]) != 27
        or f["source"] != "native"
        or f["run"] != key
        for f in frames
    ):
        raise ValueError("Not a SYS0 native record")
    return "replay", [key, frames]


if __name__ == "__main__":
    archive = ROOT / "archive" / sys.argv[1]
    index = json.loads(checked(archive / "index.json", sys.argv[2]))
    for line in sys.stdin.buffer:
        try:
            response = respond(archive, index, json.loads(line))
            print(json.dumps(response, allow_nan=False), flush=True)
        except (ValueError, KeyError, OSError, TypeError) as error:
            print(json.dumps(["error", str(error)]), flush=True)
