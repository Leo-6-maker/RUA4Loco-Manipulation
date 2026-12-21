"""Headless experiment recorder. Policies never receive injection schedules or score evidence."""

import time
from dataclasses import asdict
from math import dist

import mujoco

from rua.backends.perturb import Perturbations
from rua.core.types import HarnessConfig
from rua.evaluation.placement import sample, score
from rua.evaluation.record import encode, write_json
from rua.harness.adaptive import PublicState
from rua.harness.motion import MotionWindow
from rua.harness.runtime import Runtime
from rua.harness.strategies import execute
from rua.studio.session import DIGEST, Session


def diagnostics(events):
    errors = []
    invalid = []
    for i, e in enumerate(events):
        if e.kind == "request":
            skill = e.data["skill_name"]
        if e.kind == "release_alert":
            errors.append((e.timestamp, "release_alert", i))
        if e.kind != "result":
            continue
        v = e.data
        obs = v["evidence"]["before"]
        cube = obs["objects"]["red_cube"]

        def point(p):
            return tuple(p[k] for k in "xyz")

        if (skill in ("lift", "place") and not cube["held"]) or (
            skill == "grasp" and dist(point(cube["pose"]), point(obs["robot"]["ee"])) > 0.015
        ):
            invalid.append((i, skill, v["accepted"]))
        if v["failure_code"]:
            errors.append((e.timestamp, v["failure_code"], i))
    return errors, invalid


def episode(folder, settings, group, seed, case, arm, rev):
    dev = group == "development"
    session = Session(seed, case if dev else "none")
    b = session.backend
    cfg = HarnessConfig(
        **settings["harness"],
        precondition_check=True,
        execution_monitor=arm != "direct",
        outcome_verification=arm != "direct",
        local_recovery=arm == "repair",
    )
    session.runtime = rt = Runtime(b, cfg, skill_timeout_s=settings["timeout_s"])
    session.source = "headless"
    session.run_id = folder.name
    session.name = ("E002B" if dev else "E005") + " " + arm
    schedule = [] if dev else settings["cases"][case]
    inject = Perturbations(schedule)
    initial = asdict(b.observe())
    write_json(
        folder / "manifest.json",
        dict(
            **rev,
            group=group,
            seed=seed,
            fault=case,
            arm=arm,
            task=session.name,
            model=DIGEST,
            source=session.source,
            mujoco=mujoco.__version__,
            harness=cfg.model_dump(),
            schedule=schedule,
            initial=initial,
            initial_ctrl=b.data.ctrl.tolist(),
        ),
    )
    motion = MotionWindow()
    frames = []
    truth = []

    def observe():
        return PublicState.from_observation(b.observe(), motion.last)

    def record():
        o = b.observe()
        motion.feed(o.timestamp, o.objects["red_cube"].pose.xyz)
        frame = session.frame("running")
        frame["fault"] = case
        frames.append(frame)
        if o.timestamp > 0:
            truth.append(sample(b.model, b.data))

    def after():
        record()
        for event in reversed(inject.events):
            if "after" in event:
                break
            event["after"] = b.data.qvel[9:12].tolist()
        b.data.xfrc_applied[:] = 0

    b.before_step = lambda: inject.before(b)
    b.after_step = after
    record()
    t = time.perf_counter()
    try:
        reported = execute(rt, settings["task"], arm, observe)
        wall = time.perf_counter() - t
        stopped = b.stopped
        physical = score(truth, stopped, settings["scorer"])
        errors, invalid = diagnostics(rt.events)
        start = errors[0][0] if errors else None
        retrying = rt.retries > 0
        sim = b.data.time
        calls = len(rt.results)
        metrics = dict(
            task_success=physical,
            reported=reported,
            false_success=reported and not physical,
            safety_stop=stopped,
            calls=calls,
            duration=sim,
            wall_s=wall,
            retries=rt.retries,
            replans=rt.replans,
            failures=[v.failure_code for v in rt.results if v.failure_code],
            first_error=errors[0][1] if errors else None,
            first_error_s=start,
            retry_started=retrying,
            recovered=retrying and physical,
            recovery_s=sim - start if retrying and start is not None else None,
            invalid_followups=len(invalid),
            invalid_accepted=sum(v[2] for v in invalid),
            budget_exhausted=not reported
            and (
                rt.retries >= cfg.max_retries
                or calls >= cfg.max_calls
                or any(e.kind == "budget_exhausted" for e in rt.events)
                or sim >= cfg.max_sim_s - 1e-8
            ),
            triggered=len(inject.fired),
            planned=len(schedule),
            all_triggered=len(inject.fired) == len(schedule) > 0,
            terminal=rt.results[-1].failure_code or ("completed" if reported else "policy_stop"),
            terminal_error_mm=1000
            * dist(b.observe().objects["red_cube"].pose.xyz, b.observe().place_target.xyz),
            final_public=asdict(observe()),
        )
        frames[-1] = session.frame("done" if reported else "failed", metrics)
        frames[-1]["fault"] = case
        for key, values in [
            ("frames", frames),
            ("events", [asdict(e) for e in rt.events]),
            ("truth", truth),
        ]:
            with (folder / (key + ".jsonl")).open("x") as f:
                f.writelines(encode(v) + "\n" for v in values)
        write_json(folder / "injections.json", inject.events)
        write_json(folder / "metrics.json", metrics)
        return metrics
    finally:
        b.shutdown()
