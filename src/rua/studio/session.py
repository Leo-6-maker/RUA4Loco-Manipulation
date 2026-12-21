"""Shared headless execution path for evaluation, demo and manual runs."""

import hashlib
import json
import time
from dataclasses import asdict
from math import dist
from pathlib import Path

import mujoco as mj
import yaml

from rua.agents.scripted import run_plan
from rua.backends.mobile import DEST, MODEL, SKILLS, MobileBackend
from rua.core.types import FailureCode, HarnessConfig, Step
from rua.evaluation.record import encode, revision, run_dir, write_json
from rua.harness.runtime import Runtime
from rua.tasks import Task

CONFIG = yaml.safe_load(Path("configs/experiments/E002.yaml").read_text())
DIGEST = hashlib.sha256(MODEL.read_bytes()).hexdigest()
PLAN = ("observe", "approach_object", "reach", "grasp", "lift", "place", "retract")
TASKS = {
    "mobile_reach": Task(PLAN[:3], "reach", True),
    "mobile_pick": Task(PLAN[:5], "lift", True),
    "pick_place": Task(PLAN, "place", True),
}


def assess(b, name):
    """Use simulator state, independent of reports from the execution harness."""
    q = b.data.qpos
    xyz = q[9:12]
    ee = b.data.site("tcp").xpos
    err = dist(ee, xyz)
    place_err = dist(xyz, DEST.xyz)
    grip = len(b.contacts()) == 2 and 0.048 < 0.096 - q[7:9].sum() < 0.066
    scores = {
        "mobile_reach": err <= 0.015,
        "mobile_pick": grip and err <= 0.015 and xyz[2] >= 0.315,
        "pick_place": not b.contacts() and place_err <= 0.015 and abs(b.data.qvel[11]) < 0.02,
    }
    return {
        "task_success": bool(scores[name] and not b.stopped) if name in scores else None,
        "tcp_cube_mm": err * 1000,
        "cube_goal_mm": place_err * 1000,
        "height_m": float(xyz[2]),
        "safety_stop": b.stopped,
    }


class TracedBackend(MobileBackend):
    def step(self):
        if not self.before_step():
            return Step(failure=FailureCode.CANCELLED)
        step = super().step()
        self.after_step()
        return step


class Session:
    def __init__(self, seed=42, fault="none", target=None, options=None):
        self.seed = seed
        self.backend = TracedBackend(seed, fault, target)
        self.config = HarnessConfig(**{**CONFIG["harness"], **(options or {})})
        self.name = "ready"
        self.runtime = None
        self.start = 0
        self.source = "playground"
        self.run_id = ""

    def frame(self, state="ready", metrics=None):
        b = self.backend
        o = b.observe()
        r = self.runtime
        obj = o.objects["red_cube"]
        events = []
        skill = "-"
        if r:
            for e in r.events:
                if e.kind == "request":
                    skill = e.data["skill_name"]
                elif e.kind == "result":
                    events.append(
                        [
                            round(e.timestamp - self.start, 3),
                            skill,
                            e.data["failure_code"] or e.data["status"],
                        ]
                    )
                elif e.kind in ("recovery", "replan"):
                    events.append(
                        [round(e.timestamp - self.start, 3), e.kind, e.data.get("cause", "restart")]
                    )
        return {
            "run": self.run_id,
            "source": self.source,
            "name": self.name,
            "state": state,
            "seed": self.seed,
            "fault": b.fault,
            "model": DIGEST,
            "skill": skill,
            "t": round(o.timestamp - self.start, 4),
            "clock": round(o.timestamp, 4),
            "q": b.data.qpos.tolist(),
            "ee": o.robot.ee.xyz,
            "held": obj.held,
            "contacts": len(b.contacts()),
            "width": o.robot.gripper_width,
            "err": 1000 * dist(o.robot.ee.xyz, obj.pose.xyz),
            "events": events[-10:],
            "retries": r.retries if r else 0,
            "replans": r.replans if r else 0,
            "metrics": metrics,
        }

    def execute(
        self,
        name,
        *,
        source="playground",
        root=None,
        emit=lambda f: None,
        gate=lambda: True,
        move_x=0.58,
    ):
        if name not in TASKS and name not in SKILLS:
            raise ValueError("Unknown task or skill")
        b = self.backend
        self.name, self.source = name, source
        self.start = b.data.time
        self.runtime = r = Runtime(b, self.config, skill_timeout_s=CONFIG["skill_timeout_s"])
        experiment = (
            CONFIG["experiment_id"]
            if name == CONFIG["task"] and b.fault == CONFIG["fault"]
            else "skills"
        )
        if source == "playground":
            experiment = "playground"
        folder = run_dir(Path(root), experiment) if root else None
        self.run_id = folder.name if folder else "demo"
        if folder:
            write_json(
                folder / "manifest.json",
                {
                    **revision(),
                    "backend": b.identity,
                    "experiment_id": experiment,
                    "task": name,
                    "source": source,
                    "model": DIGEST,
                    "mujoco": mj.__version__,
                    "dt": b.capabilities.dt,
                    "timestep": b.model.opt.timestep,
                    "seed": self.seed,
                    "fault": b.fault,
                    "target": b.target,
                    "skill_timeout_s": r.skill_timeout_s,
                    "harness": self.config.model_dump(),
                    "initial_time": self.start,
                    "initial_grasp_attempts": b.grasps,
                    "initial_fault_used": b.used,
                    "initial_safety_stop": b.stopped,
                    "control_target_x": move_x if name == "move_base" else None,
                    "initial_ctrl": b.data.ctrl.tolist(),
                    "initial_qvel": b.data.qvel.tolist(),
                    "initial_qpos": b.data.qpos.tolist(),
                },
            )
        r.log("reset" if self.start == 0 else "resume", initial=asdict(b.observe()), seed=self.seed)
        frames = []

        def sample(state="running", metrics=None):
            frame = self.frame(state, metrics)
            if folder:
                frames.append(frame)
            emit(frame)

        b.before_step = gate
        b.after_step = sample
        sample()
        started = time.perf_counter()
        try:
            if name in TASKS:
                reported = run_plan(TASKS[name], r)
            else:
                args = (
                    {}
                    if name in ("observe", "retract")
                    else {"x": move_x}
                    if name == "move_base"
                    else {"object_id": "red_cube"}
                )
                reported = r.run_skill(name, args).ok
            metrics = {
                **assess(b, name),
                "reported": reported,
                "retries": r.retries,
                "replans": r.replans,
                "calls": len(r.results),
                "duration": b.data.time - self.start,
                "wall_s": time.perf_counter() - started,
                "failures": [v.failure_code for v in r.results if v.failure_code],
            }
            metrics["false_success"] = reported and metrics["task_success"] is False
            r.log("evaluation", **metrics)
            state = "done" if reported else "failed"
            if FailureCode.CANCELLED in metrics["failures"]:
                state = "cancelled"
            sample(state, metrics)
            if folder:
                (folder / "events.jsonl").write_text(
                    "".join(encode(asdict(e)) + "\n" for e in r.events)
                )
                (folder / "frames.jsonl").write_text("".join(encode(f) + "\n" for f in frames))
                write_json(folder / "metrics.tmp", metrics)
                (folder / "metrics.tmp").replace(folder / "metrics.json")
            return folder, metrics
        finally:
            b.before_step = b.after_step = None


def load_frames(folder):
    manifest = json.loads((folder / "manifest.json").read_text())
    if manifest["model"] != DIGEST:
        raise ValueError("Model has changed. Use the recorded revision for this run.")
    return [json.loads(line) for line in (folder / "frames.jsonl").read_text().splitlines()]
