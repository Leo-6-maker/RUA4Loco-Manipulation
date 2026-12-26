"""Public R33 primitive reproduction, isolated and outside the R35-B matrix.

Run under NEXT.md's physics flock in the device/network sandbox. Set RUA_R33_ROOT,
RUA_SIM_ROOT and RUA_R35B_OUTPUT_ROOT to absolute local directories, then run
python -m research.r35b.lift "$RUA_R35B_OUTPUT_ROOT/fresh-id".
Only the post-run scorer reads the simulator files.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import struct
from dataclasses import asdict
from pathlib import Path

from rua.backends.go2x5_socket import CMD_STRUCT, Go2X5SocketBackend, Go2X5SocketConfig
from rua.core.types import HarnessConfig, Observation
from rua.harness.runtime import Runtime

OBJECT = "target_cube"
HEIGHT = 0.08
REQUESTS = (
    ("observe", {}),
    ("reach", {"object_id": OBJECT}),
    ("grasp", {"object_id": OBJECT}),
    ("lift", {"object_id": OBJECT, "height": HEIGHT}),
)
STATE = struct.Struct("<64d")


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def configuration(run: Path) -> tuple[Go2X5SocketConfig, dict[str, str]]:
    interfaces = Path("/proc/net/dev").read_text().splitlines()[2:]
    if {line.split(":")[0].strip() for line in interfaces} != {"lo"}:
        raise RuntimeError("expected a private loopback-only namespace")
    if any(
        list(Path("/dev").glob(pattern))
        for pattern in ("ttyUSB*", "ttyACM*", "bus/usb", "video*", "serial")
    ):
        raise RuntimeError("unexpected hardware devices")
    root = Path(os.environ["RUA_R33_ROOT"])
    sim = Path(os.environ["RUA_SIM_ROOT"])
    outputs = Path(os.environ["RUA_R35B_OUTPUT_ROOT"])
    build = root / "outputs/SYS0-R33/build"
    scene = root / "research/r33/scenes/scene_two_station.xml"
    task = Path(
        os.environ.get(
            "RUA_OCS2_TASK_INFO",
            Path.home() / ".cache/rua-e003-r2/share/go2_x5_ocs2/config/task_floating.info",
        )
    )
    cfg = Go2X5SocketConfig(
        executable=build / "testbed33",
        scene_xml=scene,
        task_info=task,
        urdf_path=sim / "install/share/go2_x5_description/urdf/arx5_ac1_floating.urdf",
        run_dir=run,
        output_root=outputs,
        duration_ticks=650,
        disturbances=("CUBE_INIT 0.435 0.000 0.522",),
        precompiled_cache=build.parent / "cache_template",
    )
    for tree in (root, sim, Path(__file__).resolve().parents[2]):
        if outputs.resolve().is_relative_to(tree.resolve()):
            raise ValueError("expected private outputs outside the asset and code trees")
    expected = {Path(k).name: v for k, v in json.loads((build / "sha.json").read_text()).items()}
    expected[scene.name] = json.loads(scene.with_suffix(".meta.json").read_text())[
        "two_station_xml_sha256"
    ]
    assets = {}
    for path in (
        cfg.executable,
        scene,
        task,
        cfg.urdf_path,
        sim / "src/ctrl/rl_sar/policy/go2_x5/N1_s29_175632/policy.pt",
        sim / "src/ctrl/rl_sar/policy/go2_x5/base.yaml",
    ):
        if not path.is_absolute() or digest(path) != expected[path.name]:
            raise ValueError(f"unverified frozen asset {path.name}")
        assets[path.name] = expected[path.name]
    return cfg, assets


class TracedBackend(Go2X5SocketBackend):
    """Observe packet boundaries without accessing scorer inputs or logging credentials."""

    def __init__(self, cfg):
        super().__init__(cfg)
        self.frames: list[dict] = []
        self.commands: list[dict] = []

    def _recv_frame(self) -> Observation:
        obs = super()._recv_frame()
        obj = obs.objects[OBJECT]
        self.frames.append(
            {
                **self._meta,
                "skill": self._pending.request.skill_name if self._pending else None,
                "sim_s": obs.timestamp,
                "capture_s": obs.obs_timestamp,
                "object": obj.pose.xyz,
                "tcp": obs.robot.ee.xyz,
                "grip": obs.robot.gripper_width,
                "held": obj.held,
                "feet": obs.robot.feet_mask,
            }
        )
        return obs

    def _send_and_advance(self, pkt):
        fields = CMD_STRUCT.unpack(pkt)
        if fields[0]:
            self.commands.append(
                {
                    "tick": self._meta["tick"],
                    "skill": self._pending.request.skill_name if self._pending else None,
                    "proposed": fields[:8],
                }
            )
        return super()._send_and_advance(pkt)


def physical_evidence(run: Path, skills: dict, exit_code: int | None) -> dict:
    """Rebuild each terminal sample and the anchored object target from 500 Hz truth."""
    with (run / "markers.csv").open() as f:
        markers = list(csv.DictReader(f))
    with (run / "events.csv").open() as f:
        events = list(csv.DictReader(f))
    stops = [m["event"] for m in markers if m["event"].startswith("SAFETY_STOP")]
    evidence = {"verified": False, "safety": stops, "skills": {}}
    origins = [int(m["step"]) for m in markers if m["event"] == "origin"]
    if len(origins) != 1:
        return evidence
    origin = origins[0]
    data = (run / "states.bin").read_bytes()
    if len(data) % STATE.size or len(data) <= origin * STATE.size:
        return evidence
    states = list(STATE.iter_unpack(data))
    if any(i != s[0] or not all(map(math.isfinite, s)) for i, s in enumerate(states)):
        return evidence
    hold = [int(m["step"]) for m in markers if m["event"] == "HOLD"]
    released = [int(e["step"]) for e in events if e["event"] == "release"]
    tail = states[hold[0] :] if len(hold) == 1 else []
    violations = sum(s[4] != 15 or s[5] != 0 or s[6] != 0 or s[62] > 28.0 for s in states[origin:])
    clean = (
        exit_code == 0
        and not stops
        and violations == 0
        and markers[-1]["step"] == "END"
        and released == hold
        and len(tail) == 120
        and all(s[2] == 3 for s in tail)
    )
    evidence.update(
        origin_step=origin,
        hold_steps=len(tail),
        clean_end=clean,
        violations=violations,
        events=[e["event"] for e in events],
    )
    for skill, item in skills.items():
        k0, k1 = (origin + 5 * item[key] for key in ("start_tick", "end_tick"))
        if not origin <= k0 < k1 < len(states):
            return evidence
        first, last = states[k0], states[k1]
        tcp, obj = last[15:18], last[49:52]
        held = last[59] == 3
        result = {
            "k": k1,
            "tcp": tcp,
            "object": obj,
            "held": held,
            "support": int(last[61]),
            "grip": last[45:47],
            "tcp_to_object_mm": 1000 * math.dist(tcp, obj),
        }
        ok = last[4] == 15 and not last[5] and not last[6]
        if skill in ("reach", "grasp"):
            ok = ok and math.dist(tcp, obj) < 0.015 and (skill != "grasp" or held)
        elif skill == "lift":
            target = (*first[49:51], first[51] + HEIGHT)
            miss = math.dist(target, obj)
            result.update(
                start=first[49:52],
                goal=target,
                error_mm=miss * 1000,
                dz_mm=(obj[2] - first[51]) * 1000,
                held_through_tail=all(s[59] == 3 for s in states[k0:]),
                last_obj=states[-1][49:52],
            )
            ok = ok and first[59] == 3 and held and last[61] == 0 and miss < 0.015
        result["verified"] = ok
        evidence["skills"][skill] = result
    evidence["verified"] = (
        clean
        and len(skills) == len(REQUESTS)
        and all(s["verified"] for s in evidence["skills"].values())
    )
    return evidence


def run_lift(run: Path) -> bool:
    cfg, assets = configuration(run)
    backend = TracedBackend(cfg)
    skills = {}
    errors = []
    summary = {
        "assets": assets,
        "skills": skills,
        "errors": errors,
        "release_confirmed": False,
        "hold_drained": False,
    }
    try:
        backend.reset(seed=33)
        rt = Runtime(
            backend,
            HarnessConfig(
                max_obs_age_s=0.025,
                require_gait_settle=True,
                min_settled_steps=55,
                max_calls=20,
                max_sim_s=12.0,
            ),
            skill_timeout_s=5.0,
        )
        for name, args in REQUESTS:
            start = backend.frames[-1]["tick"]
            result = rt.call(name, args)
            skills[name] = {
                "start_tick": start,
                "end_tick": backend.frames[-1]["tick"],
                "result": asdict(result),
                "verified": result.verified,
            }
            if not result.verified:
                break
        summary["runtime_events"] = [asdict(e) for e in rt.events]
        summary["release_confirmed"] = backend.release_hold()
        summary["hold_drained"] = backend.drain_hold()
    except Exception as exc:
        if not backend.run_created:
            raise
        errors.append(f"run:{type(exc).__name__}")
    finally:
        backend.shutdown()
    summary.update(
        exit_code=backend.exit_code,
        fault=backend.fault,
        protection=backend.protection is not None,
        proposals=backend.commands,
    )
    with (run / "lift_frames.jsonl").open("x") as stream:
        for frame in backend.frames:
            print(json.dumps(frame, allow_nan=False), file=stream)
    try:
        summary["physical"] = physical_evidence(run, skills, backend.exit_code)
    except (ValueError, OSError, IndexError, KeyError) as exc:
        errors.append(f"scoring:{type(exc).__name__}")
    summary["passed"] = bool(
        not errors
        and not backend.fault
        and summary["release_confirmed"]
        and summary["hold_drained"]
        and summary["physical"]["verified"]
        and all(s["verified"] for s in skills.values())
    )
    summary["sha256"] = {
        name: digest(run / name)
        for name in (
            "markers.csv",
            "events.csv",
            "ticks.bin",
            "states.bin",
            "plant.log",
            "disturbances.txt",
            "lift_frames.jsonl",
        )
        if (run / name).is_file()
    }
    with (run / "lift.json").open("x") as f:
        json.dump(summary, f, indent=2, allow_nan=False)
    print(
        json.dumps(
            {
                key: summary.get(key)
                for key in ("passed", "fault", "exit_code", "errors", "physical")
            }
        )
    )
    return summary["passed"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_run_path", type=Path)
    raise SystemExit(0 if run_lift(parser.parse_args().new_run_path) else 1)
