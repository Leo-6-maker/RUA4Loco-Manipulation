"""Minimal CPU dynamics check, with rendering explicitly separated."""

import platform
from pathlib import Path
from time import perf_counter

import mujoco as mj
import numpy as np


def check(model_path: Path, steps: int = 20000) -> dict:
    model = mj.MjModel.from_xml_path(str(model_path))
    data = mj.MjData(model)
    z0 = float(data.qpos[2])
    dt = model.opt.timestep
    if steps < 1000 or model.nq != 7 or model.opt.gravity[2] >= 0:
        raise ValueError("Expected a free box, downward gravity and >= 1000 steps")
    t0 = perf_counter()
    mj.mj_step(model, data, nstep=50)
    z1 = float(data.qpos[2])
    mj.mj_step(model, data, nstep=steps - 50)
    elapsed = perf_counter() - t0
    z = float(data.qpos[2])
    speed = float(np.linalg.norm(data.qvel))
    if not (
        np.isfinite(data.qpos).all()
        and np.isclose(data.time, dt * steps)
        and z0 > z1 > z
        and abs(z - 0.05) < 0.002
        and speed < 0.001
        and data.ncon > 0
    ):
        raise RuntimeError(f"Unexpected box dynamics {z0=}, {z1=}, {z=}, {speed=}, {data.ncon=}")
    return dict(
        backend="mujoco-box-drop",
        version=mj.mj_versionString(),
        python=platform.python_version(),
        os=platform.system(),
        machine=platform.machine(),
        steps=steps,
        simulation_s=data.time,
        dt=dt,
        wall_s=elapsed,
        steps_per_second=steps / elapsed,
        initial_z_m=z0,
        early_z_m=z1,
        rest_z_m=z,
        final_speed_norm=speed,
        contacts=data.ncon,
    )


def render(model_path: Path) -> dict:
    model = mj.MjModel.from_xml_path(str(model_path))
    data = mj.MjData(model)
    mj.mj_step(model, data, nstep=1500)
    with mj.Renderer(model, height=240, width=320) as renderer:
        renderer.update_scene(data, camera="side")
        rgb = renderer.render()
        red_pixels = int(
            np.count_nonzero((rgb[:, :, 0] > 90) & (rgb[:, :, 1] < 70) & (rgb[:, :, 2] < 70))
        )
        if rgb.shape != (240, 320, 3) or red_pixels < 40:
            raise RuntimeError(f"Missing box in frame {rgb.shape=} {red_pixels=}")
    return {"shape": list(rgb.shape), "red_pixels": red_pixels}
