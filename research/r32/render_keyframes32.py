"""Render 3D MuJoCo EGL filmstrip PNGs directly from recorded R32 states.bin trajectories."""

from __future__ import annotations

import os
import struct
import zlib
from pathlib import Path

os.environ.setdefault("MUJOCO_GL", "egl")
import mujoco as mj
import numpy as np

SCENE_TABLE = Path(
    "/home/leon/projects/rua-sys0-r32-harness/research/r32/scenes/scene_tabletop.xml"
)
DEFAULT_LEGS = np.array(
    [0.1, 0.8, -1.5, -0.1, 0.8, -1.5, 0.1, 1.0, -1.5, -0.1, 1.0, -1.5], dtype=np.float64
)


def save_png(path: Path, rgb: np.ndarray) -> None:
    """Zero-dependency pure-Python PNG encoder for uint8 (H, W, 3) RGB arrays."""
    h, w, c = rgb.shape
    assert c == 3 and rgb.dtype == np.uint8

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + rgb[y].tobytes() for y in range(h))
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, level=6))
    png += chunk(b"IEND", b"")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


def render_strip(
    states_bin: Path, step_indices: list[int], out_png: Path, width: int = 360, height: int = 270
) -> Path:
    st = np.fromfile(states_bin, dtype="<f8").reshape(-1, 64)
    m = mj.MjModel.from_xml_path(str(SCENE_TABLE))
    d = mj.MjData(m)
    cam = mj.MjvCamera()
    cam.type = mj.mjtCamera.mjCAMERA_FREE
    cam.lookat[:] = [0.28, 0.04, 0.44]
    cam.distance = 0.92
    cam.azimuth = 132.0
    cam.elevation = -22.0

    renderer = mj.Renderer(m, height=height, width=width)
    frames = []
    for idx in step_indices:
        idx = int(np.clip(idx, 0, len(st) - 1))
        row = st[idx]
        d.qpos[0:3] = row[8:11]
        d.qpos[3:7] = row[11:15]
        d.qpos[7:19] = DEFAULT_LEGS
        d.qpos[19:25] = row[27:33]
        d.qpos[25:27] = row[45:47]
        if m.nq >= 34:
            d.qpos[27:30] = row[49:52]
            d.qpos[30:34] = row[52:56]
        mj.mj_forward(m, d)
        renderer.update_scene(d, camera=cam)
        frames.append(renderer.render().copy())
    renderer.close()

    # Compose horizontal filmstrip with 4px dark separator bars
    sep = np.full((height, 4, 3), 24, dtype=np.uint8)
    pieces = []
    for i, fr in enumerate(frames):
        if i > 0:
            pieces.append(sep)
        pieces.append(fr)
    strip = np.concatenate(pieces, axis=1)
    save_png(out_png, strip)
    return out_png


if __name__ == "__main__":
    import csv
    import sys

    run_dir = Path(sys.argv[1])
    out_png = Path(sys.argv[2])
    st_path = run_dir / "states.bin"
    st = np.fromfile(st_path, dtype="<f8").reshape(-1, 64)
    with (run_dir / "markers.csv").open() as f:
        mks = list(csv.DictReader(f))
    k0 = next(int(m["step"]) for m in mks if m["event"] == "origin")
    kh = next((int(m["step"]) for m in mks if m["event"] == "HOLD"), len(st) - 1)
    span = max(100, kh - k0)
    # 5 keyframes: 10% (pregrasp), 32% (grasp/slip), 55% (drop/recover), 78% (re-transport), 97% (final placement)
    idxs = [k0 + int(span * frac) for frac in (0.10, 0.32, 0.55, 0.78, 0.97)]
    render_strip(st_path, idxs, out_png)
    print("Rendered strip:", out_png, out_png.stat().st_size, "bytes")
