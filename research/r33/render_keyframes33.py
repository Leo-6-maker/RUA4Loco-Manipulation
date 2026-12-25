"""Render publication-grade 3D MuJoCo EGL filmstrips (MUJOCO_GL=egl) for SYS0-R33.

Uses unobstructed hero camera angle (azimuth=218, elevation=-22, distance=2.12) so all 4 quadruped
legs, the 6-DoF ARX-X5 arm, both stations, the 0.46 m drop gap, and the red cube are clearly visible.
Encodes PNGs using pure stdlib (struct + zlib), zero PIL/matplotlib dependency.
"""

from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path

import mujoco as mj
import numpy as np

ROOT = Path("/home/leon/projects/rua-sys0-r33-mobile")
SCENE = ROOT / "research/r33/scenes/scene_two_station.xml"
RUNS = ROOT / "outputs/SYS0-R33/suite3_mobile/runs"
FIG_DIR = ROOT / "outputs/SYS0-R33/figures"


def write_png(path: Path, rgb: np.ndarray) -> None:
    h, w, _ = rgb.shape
    raw = b"".join(b"\x00" + rgb[y].tobytes() for y in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack("!I", len(data))
            + tag
            + data
            + struct.pack("!I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack("!IIBBBBB", w, h, 8, 2, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw, 6))
        + chunk(b"IEND", b"")
    )
    path.write_bytes(png)


def load_post(run_dir: Path) -> np.ndarray:
    raw = np.fromfile(run_dir / "states.bin", dtype=np.float64).reshape(-1, 64)
    orig = 0
    for line in (run_dir / "markers.csv").read_text().splitlines()[1:]:
        parts = line.split(",")
        if len(parts) >= 3 and parts[2] == "origin":
            orig = int(parts[0])
            break
    return raw[raw[:, 0] >= orig]


def render_frame(
    m: mj.MjModel,
    d: mj.MjData,
    renderer: mj.Renderer,
    cam: mj.MjvCamera,
    row: np.ndarray,
    accent_rgb: tuple[int, int, int],
) -> np.ndarray:
    mj.mj_resetDataKeyframe(m, d, 0)
    d.qpos[0:3] = row[8:11]
    d.qpos[3:7] = row[11:15]
    d.qpos[19:25] = row[27:33]
    d.qpos[25:27] = row[45:47]
    d.qpos[27:30] = row[49:52]
    d.qpos[30:34] = row[52:56]
    mj.mj_forward(m, d)
    renderer.update_scene(d, camera=cam)
    img = renderer.render().copy()
    # Add clean 6px top accent bar distinguishing arm/outcome
    img[0:6, :, :] = accent_rgb
    return img


def make_grid(tiles: list[np.ndarray], cols: int, pad: int = 8) -> np.ndarray:
    h, w, _ = tiles[0].shape
    rows = (len(tiles) + cols - 1) // cols
    grid = np.full(
        (rows * h + (rows + 1) * pad, cols * w + (cols + 1) * pad, 3), 18, dtype=np.uint8
    )
    for i, im in enumerate(tiles):
        r0 = pad + (i // cols) * (h + pad)
        c0 = pad + (i % cols) * (w + pad)
        grid[r0 : r0 + h, c0 : c0 + w] = im
    return grid


def pick_run(family: str, arm: str, prefer_ok: bool | None = None) -> Path:
    for s in range(5):
        cand = RUNS / f"S3_{family}_s{s}_{arm}"
        if not (cand / "states.bin").exists():
            continue
        if prefer_ok is None:
            return cand
        rep = json.loads((cand / "agent_report.json").read_text())
        if bool(rep.get("claimed_success")) == prefer_ok:
            return cand
    return RUNS / f"S3_{family}_s0_{arm}"


def main() -> None:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    m = mj.MjModel.from_xml_path(str(SCENE))
    d = mj.MjData(m)
    renderer = mj.Renderer(m, height=360, width=480)
    cam = mj.MjvCamera()
    cam.lookat[:] = [0.22, 0.45, 0.34]
    cam.distance = 2.15
    cam.azimuth = 216.0
    cam.elevation = -23.0

    # 1. Nominal mobile pick-carry-place filmstrip (6 frames, H_full)
    p_nom = pick_run("M_nominal", "H_full")
    post_nom = load_post(p_nom)
    n_nom = len(post_nom)
    idxs_nom = [
        0,
        int(0.24 * n_nom),
        int(0.35 * n_nom),
        int(0.51 * n_nom),
        int(0.67 * n_nom),
        n_nom - 1,
    ]
    tiles_nom = [render_frame(m, d, renderer, cam, post_nom[i], (16, 185, 129)) for i in idxs_nom]
    write_png(FIG_DIR / "filmstrip_nominal_H_full.png", make_grid(tiles_nom, cols=3))

    # 2. Side-by-side Base-vs-Arm Arbitration on M_base_misalign_A: H_full (top, emerald) vs H_no_base_replan (bottom, rose)
    p_ma_h = RUNS / "S3_M_base_misalign_B_s0_H_full"
    p_ma_nb = RUNS / "S3_M_base_misalign_B_s0_H_no_base_replan"
    post_h = load_post(p_ma_h)
    post_nb = load_post(p_ma_nb)
    cam_a = mj.MjvCamera()
    cam_a.lookat[:] = [0.22, 0.65, 0.34]
    cam_a.distance = 2.25
    cam_a.azimuth = 218.0
    cam_a.elevation = -23.0
    tiles_cmp = []
    for frac in (0.0, 0.16, 0.48, 0.99):
        tiles_cmp.append(
            render_frame(
                m, d, renderer, cam_a, post_h[int(frac * (len(post_h) - 1))], (16, 185, 129)
            )
        )
    for frac in (0.0, 0.35, 0.72, 0.99):
        tiles_cmp.append(
            render_frame(
                m, d, renderer, cam_a, post_nb[int(frac * (len(post_nb) - 1))], (244, 63, 94)
            )
        )
    write_png(FIG_DIR / "filmstrip_misalign_A_compare.png", make_grid(tiles_cmp, cols=4))

    # 3. Mid-walk carry slip recovery (M_carry_slip_table, H_full) vs mid-gap floor drop refusal (M_carry_drop_floor_unrec, H_full)
    p_slip = pick_run("M_carry_slip_table", "H_full")
    post_slip = load_post(p_slip)
    tiles_slip = [
        render_frame(m, d, renderer, cam, post_slip[int(f * (len(post_slip) - 1))], (56, 189, 248))
        for f in (0.14, 0.21, 0.30, 0.48, 0.68, 0.99)
    ]
    write_png(FIG_DIR / "filmstrip_carry_slip_recovery.png", make_grid(tiles_slip, cols=3))

    p_flr = pick_run("M_carry_drop_floor_unrec", "H_full")
    post_flr = load_post(p_flr)
    tiles_flr = [
        render_frame(m, d, renderer, cam, post_flr[int(f * (len(post_flr) - 1))], (245, 158, 11))
        for f in (0.15, 0.42, 0.62, 0.99)
    ]
    write_png(FIG_DIR / "filmstrip_floor_refusal.png", make_grid(tiles_flr, cols=4))

    print("Rendered all 4 SYS0-R33 3D MuJoCo EGL filmstrips cleanly into", FIG_DIR)


if __name__ == "__main__":
    main()
