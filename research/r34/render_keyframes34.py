"""Render publication-grade 3D MuJoCo EGL filmstrips (MUJOCO_GL=egl) for SYS0-R34.

Generates 4 crisp 3D filmstrips (with true leg gait qpos[7:19], 6-DoF arm, gripper, and cube pose):
  1. filmstrip_r34_lstation_90deg.png       — 6-frame real +90 deg RL yaw-turn carry on held-out L-station
  2. filmstrip_r34_H1_win_vs_B1.png         — Synchronized H1 win (clean time-infeasible HOLD @ 31.4s)
                                              vs B1 loss (blind late walk & timeout @ 42.6s) on F7_s0
  3. filmstrip_r34_B1_win_deployable.png    — Synchronized B1 win (re-center + deliver 6.4mm) vs H1 loss
                                              (borderline arm_only drop under noisy vision) on D34_F6_s5
  4. filmstrip_r34_F2_path_efficiency.png   — Synchronized H1 (-28% path, arm_only) vs B1 (extra walks)
                                              on C34_F2_borderline_offset_nudge_s0
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import mujoco as mj
import numpy as np

ROOT = Path("/home/leon/projects/rua-sys0-r34-decision")
SCENE_PAR = ROOT / "research/r34/scenes/scene_two_station.xml"
SCENE_L = ROOT / "research/r34/scenes/scene_l_station.xml"
OUT_ROOT = ROOT / "outputs/SYS0-R34"
FIG_DIR = OUT_ROOT / "figures"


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
    d.qpos[7:19] = row[15:27]
    d.qpos[19:25] = row[27:33]
    d.qpos[25:27] = row[45:47]
    d.qpos[27:30] = row[49:52]
    d.qpos[30:34] = row[52:56]
    mj.mj_forward(m, d)
    renderer.update_scene(d, camera=cam)
    img = renderer.render().copy()
    img[0:7, :, :] = accent_rgb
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


def sample_times(post: np.ndarray, times_s: list[float]) -> list[np.ndarray]:
    out = []
    for ts in times_s:
        idx = min(len(post) - 1, max(0, int(round(ts / 0.002))))
        out.append(post[idx])
    return out


def main() -> None:
    FIG_DIR.mkdir(parents=True, exist_ok=True)

    # --- A. Held-Out 90-deg L-Station Filmstrip (6 frames, real +90 deg yaw-turn carry!) ---
    m_l = mj.MjModel.from_xml_path(str(SCENE_L))
    d_l = mj.MjData(m_l)
    r_l = mj.Renderer(m_l, height=360, width=480)
    cam_l = mj.MjvCamera()
    cam_l.lookat[:] = [0.12, 0.34, 0.34]
    cam_l.distance = 2.25
    cam_l.azimuth = 232.0
    cam_l.elevation = -26.0
    post_l = load_post(OUT_ROOT / "confirm34_lstation/L34_L1_nominal_90deg_s0_H1")
    tiles_l = [
        render_frame(m_l, d_l, r_l, cam_l, row, (16, 185, 129))
        for row in sample_times(post_l, [3.0, 8.2, 12.0, 15.5, 19.5, 23.0])
    ]
    write_png(FIG_DIR / "filmstrip_r34_lstation_90deg.png", make_grid(tiles_l, cols=3))

    # --- B. Parallel Two-Station Hero Comparisons ---
    m_p = mj.MjModel.from_xml_path(str(SCENE_PAR))
    d_p = mj.MjData(m_p)
    r_p = mj.Renderer(m_p, height=360, width=480)
    cam_p = mj.MjvCamera()
    cam_p.lookat[:] = [0.22, 0.45, 0.34]
    cam_p.distance = 2.15
    cam_p.azimuth = 216.0
    cam_p.elevation = -23.0

    # 2. H1 Win vs B1 Loss on C34_F7_late_time_infeasible_b_s0 (top=H1 emerald HOLD @31.4s, bottom=B1 rose timeout @42.6s)
    p_f7_h1 = load_post(OUT_ROOT / "confirm34_oracle/C34_F7_late_time_infeasible_b_s0_H1")
    p_f7_b1 = load_post(OUT_ROOT / "confirm34_oracle/C34_F7_late_time_infeasible_b_s0_B1")
    ts_f7 = [10.0, 29.0, 32.0, 41.5]
    tiles_f7 = [
        render_frame(m_p, d_p, r_p, cam_p, row, (16, 185, 129))
        for row in sample_times(p_f7_h1, ts_f7)
    ] + [
        render_frame(m_p, d_p, r_p, cam_p, row, (244, 63, 94))
        for row in sample_times(p_f7_b1, ts_f7)
    ]
    write_png(FIG_DIR / "filmstrip_r34_H1_win_vs_B1.png", make_grid(tiles_f7, cols=4))

    # 3. B1 Win vs H1 Loss under Deployable Noisy Obs on D34_F6_sideways_cube_nudge_s5
    #    (top=B1 sky-blue re-center & deliver 6.4mm, bottom=H1 amber borderline arm_only drop!)
    p_f6_b1 = load_post(OUT_ROOT / "confirm34_deployable/D34_F6_sideways_cube_nudge_s5_B1")
    p_f6_h1 = load_post(OUT_ROOT / "confirm34_deployable/D34_F6_sideways_cube_nudge_s5_H1")
    ts_f6 = [2.0, 10.0, 23.0, 39.0]
    tiles_f6 = [
        render_frame(m_p, d_p, r_p, cam_p, row, (14, 165, 233))
        for row in sample_times(p_f6_b1, ts_f6)
    ] + [
        render_frame(m_p, d_p, r_p, cam_p, row, (245, 158, 11))
        for row in sample_times(p_f6_h1, ts_f6)
    ]
    write_png(FIG_DIR / "filmstrip_r34_B1_win_deployable.png", make_grid(tiles_f6, cols=4))

    # 4. Borderline Path Efficiency on C34_F2_borderline_offset_nudge_s0 (top=H1 arm_only 1.05m, bottom=B1 base_reposition 1.46m)
    p_f2_h1 = load_post(OUT_ROOT / "confirm34_oracle/C34_F2_borderline_offset_nudge_s0_H1")
    p_f2_b1 = load_post(OUT_ROOT / "confirm34_oracle/C34_F2_borderline_offset_nudge_s0_B1")
    ts_f2 = [4.0, 14.0, 25.0, 36.5]
    tiles_f2 = [
        render_frame(m_p, d_p, r_p, cam_p, row, (16, 185, 129))
        for row in sample_times(p_f2_h1, ts_f2)
    ] + [
        render_frame(m_p, d_p, r_p, cam_p, row, (99, 102, 241))
        for row in sample_times(p_f2_b1, ts_f2)
    ]
    write_png(FIG_DIR / "filmstrip_r34_F2_path_efficiency.png", make_grid(tiles_f2, cols=4))

    print("Rendered all 4 SYS0-R34 3D MuJoCo EGL filmstrips cleanly into", FIG_DIR)


if __name__ == "__main__":
    main()
