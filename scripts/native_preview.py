"""Generate a static native preview from the initial MJCF pose. No stepping or commands."""

import argparse
from pathlib import Path

from rua.evaluation.record import write_json
from rua.studio.native import SCENE, NativeModel
from rua.studio.native_stream import snapshot


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("workspace", type=Path)
    model = NativeModel(p.parse_args().workspace / SCENE)
    data = snapshot(model, model.model.qpos0, 0.0, 0.0, {}, "MJCF", "PREVIEW", "MODEL")
    data["state"] = "ready"
    root = Path("outputs")
    root.mkdir(exist_ok=True)
    write_json(root / "native_preview.json", data)
    print(data["model"], model.model.nq, model.model.nmesh)


if __name__ == "__main__":
    main()
