"""Live end-to-end smoke test driving frozen Go2-X5 testbed33 via unified src/rua/ Runtime + Go2X5SocketBackend."""

from __future__ import annotations

import json
from pathlib import Path

from rua.backends.go2x5_socket import Go2X5SocketBackend, Go2X5SocketConfig
from rua.core.types import HarnessConfig, Pose
from rua.harness.runtime import Runtime

ROOT = Path("/home/leon/projects/rua-sys0-r33-mobile")
OUT = ROOT / "outputs/SYS0-R33/core_runtime_smoke"


def main() -> None:
    cfg = Go2X5SocketConfig(
        executable=ROOT / "outputs/SYS0-R33/build/testbed33",
        scene_xml=ROOT / "research/r33/scenes/scene_two_station.xml",
        task_info=Path.home() / ".cache/rua-e003-r2/share/go2_x5_ocs2/config/task_floating.info",
        urdf_path=Path(
            "/home/leon/projects/wbc_mujoco_minimal/install/share/go2_x5_description/urdf/arx5_ac1_floating.urdf"
        ),
        run_dir=OUT / "live_run",
        object_id="target_cube",
        place_target=Pose(0.425, 0.900, 0.522),
        phase=0,
        shift=0,
        duration_ticks=650,
        init_grip=0.044,
        disturbances=("CUBE_INIT 0.435 0.000 0.522",),
        precompiled_cache=ROOT / "outputs/SYS0-R33/cache_template",
    )
    backend = Go2X5SocketBackend(cfg)
    try:
        obs0 = backend.reset(seed=33)
        hcfg = HarnessConfig(
            outcome_verification=True,
            active_cancel=True,
            fault_diagnosis=True,
            arm_replan=True,
            base_reposition=True,
            max_obs_age_s=0.03,
            require_gait_settle=True,
            min_settled_steps=50,
            max_calls=20,
            max_sim_s=12.0,
        )
        rt = Runtime(backend, hcfg, skill_timeout_s=5.0)
        r_obs = rt.call("observe", {})
        r_reach = rt.call("reach", {"object_id": "target_cube"})
        r_grasp = rt.call("grasp", {"object_id": "target_cube"})
        r_lift = rt.call("lift", {"object_id": "target_cube", "height": 0.08})
        obs_end = backend.observe()
        backend.release_hold()

        summary = {
            "backend_identity": backend.identity,
            "initial_base": list(obs0.robot.base.xyz),
            "initial_obj": list(obs0.objects["target_cube"].pose.xyz),
            "observe_status": str(r_obs.status),
            "reach_status": str(r_reach.status),
            "grasp_status": str(r_grasp.status),
            "lift_status": str(r_lift.status),
            "final_obj_z": round(obs_end.objects["target_cube"].pose.z, 4),
            "final_held": obs_end.objects["target_cube"].held,
            "final_feet_mask": obs_end.robot.feet_mask,
            "safety_stop": obs_end.robot.safety_stop,
            "n_events": len(rt.events),
            "live_smoke_passed": bool(
                r_obs.ok
                and r_reach.ok
                and r_grasp.ok
                and not obs_end.robot.safety_stop
                and obs_end.objects["target_cube"].pose.z > 0.55
            ),
        }
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "smoke_summary.json").write_text(json.dumps(summary, indent=2))
        print(json.dumps(summary, indent=2))
        assert summary["live_smoke_passed"], f"Live core runtime smoke failed: {summary}"
    finally:
        backend.shutdown()


if __name__ == "__main__":
    main()
