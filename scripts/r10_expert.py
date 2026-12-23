"""Offline H40 / P10 replay and synthetic reference transport."""

import copy
import math

import numpy as np
from r7_common import rows
from r10_campaign import AUTH, read, require, save
from r10_effects import Hold, effects, grasp
from r10_pure import bound, load, packet, paired, pose

from rua.harness.evidence import canonical


def rejects(fn):
    try:
        fn()
    except ValueError as e:
        return str(e)
    raise AssertionError("expected refusal")


def fixtures(out, a, cfg):
    data = []
    actual = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    hold = np.tile([0, 0, 0, 1, 0, 0, 0, 1, 0, 1.0], (40, 1))
    doc = packet(a, hold)
    require(
        doc["_pi0294"] == cfg["packet"] and len(doc["ee"]["waypoints"]) == cfg["count"],
        "packet pin",
    )
    for mm in cfg["measured_z"]:
        actual[2] = mm * 0.001
        result = paired(a, doc, actual, cfg["now_s"])
        for name, d in result.items():
            jump = mm if name == "default" else 0
            require(
                abs(d["first_jump_mm"] - jump) < 1e-9 and abs(d["max_mm"] - mm) < 1e-9, "scalar"
            )
            data.append(
                dict(
                    source="SYNTHETIC",
                    mm=mm,
                    path=name,
                    jump_mm=d["first_jump_mm"],
                    max_mm=d["max_mm"],
                    first_fail_s=d["first_out_s"],
                    accepted=None,
                )
            )
    rows(out / "binding.csv", data)
    invalid = []
    for change in cfg["independent_reject_mutations"]:
        d = copy.deepcopy(doc)
        if "count" in change:
            d["ee"]["waypoints"] = d["ee"]["waypoints"][: change["count"]]
        now = change.get("now_s", 1.0)
        d["_pi0294"].update({k: v for k, v in change.items() if k in d["_pi0294"]})
        error = rejects(lambda d=d, now=now: bound(a, d, actual, now))
        invalid.append(dict(mutation=change, rejection=error))
    save(out / "rejects.json", invalid)


def transport(a, actual, ref, delta, turn=None):
    u = np.linspace(0, 1, 40)
    u = u**3 * (10 - 15 * u + 6 * u * u)
    path = np.tile(actual, (40, 1, 1))
    path[:, :3, 3] += u[:, None] * np.asarray(delta)
    if turn is not None:
        path[:, :3, :3] = [a.rotation_increment(turn * f) @ actual[:3, :3] for f in u]
    raw = np.column_stack(
        [path[:, :3, 3], a.rotation_matrix_to_rot6d_rows(path[:, :3, :3]), np.ones(40)]
    )
    p = a.FiftyMsProgram(raw, actual, ref, np.array([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0]))
    installed = a.matrix10(p.reference_path)
    inverse = installed.copy()
    inverse[:, :3, 3] += actual[:3, 3] - ref[:3, 3]
    inverse[:, :3, :3] = actual[:3, :3] @ ref[:3, :3].T @ installed[:, :3, :3]
    require(np.allclose(inverse, path, atol=1e-12, rtol=0), "transport inverse")
    return p, float(np.max(np.abs(inverse - path)))


def increment(out, a, cfg):
    actual = np.eye(4)
    ref = np.eye(4)
    actual[2, 3] = cfg["measured_mm"] * 0.001
    table = []
    for goal, want in zip(cfg["desired_mm"], cfg["expected_installed_mm"], strict=True):
        p, _ = transport(a, actual, ref, [0, 0, goal * 0.001 - actual[2, 3]])
        obtained = p.reference_path[-1, 2] * 1000
        require(math.isclose(obtained, want, abs_tol=1e-10), "z increment")
        table.append(
            dict(
                case="initial",
                desired_mm=goal,
                actual_mm=32,
                ref_mm=0,
                absolute_mm=goal,
                increment_mm=goal - 32,
                installed_mm=obtained,
                accepted=None,
            )
        )
    partial = cfg["example_partial_follow"]
    ref[2, 3] = 0.005
    actual[2, 3] = partial["measured_next_mm"] * 0.001
    for name, delta in [
        ("repeat_old_delta", 5),
        ("observed_residual", partial["goal_mm"] - partial["measured_next_mm"]),
    ]:
        p, _ = transport(a, actual, ref, [0, 0, delta * 0.001])
        table.append(
            dict(
                case=name,
                desired_mm=37,
                actual_mm=35.5,
                ref_mm=5,
                absolute_mm=37,
                increment_mm=delta,
                installed_mm=p.reference_path[-1, 2] * 1000,
                accepted=None,
            )
        )
    require(abs(table[-1]["installed_mm"] - 6.5) < 1e-9, "partial")
    rows(out / "deltas.csv", table)
    actual[:3, 3] = [0.294, 0.016, 0.60]
    ref[:3, 3] = [0.286, 0.005, 0.58]
    actual[:3, :3] = a.rotation_increment(np.array([0.15, -0.25, 0.11]))
    ref[:3, :3] = a.rotation_increment(np.array([-0.12, -0.03, 0.06]))
    p, error = transport(a, actual, ref, [0.002, -0.003, 0.004], np.array([0.003, 0.005, -0.019]))
    d = packet(a, p.preview(0))
    b = paired(a, d, pose(a, actual), 1.0)
    require(
        b["legacy"]["first_angle_rad"] > 0.1 and b["default"]["first_angle_rad"] < 1e-6,
        "first orientation",
    )
    save(
        out / "se3.json",
        dict(
            source="SYNTHETIC",
            max_matrix_difference=error,
            actual=pose(a, actual),
            previous=pose(a, ref),
            desired=p.desired_path.tolist(),
            installed=p.reference_path.tolist(),
            bound=b,
            accepted=None,
        ),
    )


def make(a, initial, condition="F1"):
    return a.BudgetTeacher(initial, dict(mode="M_FREE", family=condition))


def clock_tests(out, a, cfg):
    m = np.eye(4)
    s = dict(tcp=m, object_pose=m, native_step=a.START)
    t = make(a, s)
    p, _ = t.decide(s, m, np.array([0, 0, 0, 0, 0, 0, 1]))
    illegal = {
        str(dt): rejects(lambda dt=dt: t.commit(p, a.START + dt))
        for dt in cfg["reject_after_steps"]
    }
    illegal["wrong_program"] = rejects(lambda: t.commit(copy.copy(p), a.START + 250))
    ref = t.commit(p, a.START + cfg["commit_after_steps"])
    require(np.allclose(ref, a.matrix10(p.reference_path[cfg["commit_knot"]])), "commit row")
    illegal["duplicate"] = rejects(lambda: t.commit(p, a.START + 250))
    illegal["skip"] = rejects(
        lambda: t.decide(dict(s, native_step=a.START + 500), ref, np.zeros(7))
    )
    illegal["no_renewal"] = rejects(lambda: a.require_live_window(1.0, 1.35, 25))
    illegal["stale_install_source"] = rejects(lambda: a.require_install_clock(1.0, 1.35))
    require(a.reference_expired(1.4, 1.4) and not a.reference_expired(1.4, 1.399), "expiry")
    save(
        out / "clock.json",
        dict(
            refusals=illegal,
            commit_step=a.START + 250,
            reference=pose(a, ref),
            semantics="Offline index and source-age tests only. Finger freshness contrasted using the historical install clock, no driver.",
        ),
    )


def rollout(a, follow, condition):
    """A counterfactual measurement rule, never an achieved state label."""
    cube = np.eye(4)
    cube[:3, 3] = [0.30, 0.01, 0.46]
    tcp = cube.copy()
    tcp[:3, 3] += [0, -0.0017, 0.10]
    ref = tcp.copy()
    ref[2, 3] -= 0.032
    initial = dict(tcp=tcp, object_pose=cube)
    t = make(a, initial, condition)
    stage_clock = a.StageClock(a.START)
    contact = Hold()
    step = a.START
    grasped = False
    obj = cube.copy()
    epoch = None
    wire_seq = 0
    for i in range(a.MAX_QUERIES):
        sample = dict(tcp=tcp, object_pose=obj, native_step=step, native_grasp=grasped)
        t.goal(sample)
        budget = stage_clock.observe(t.stage, step)
        if budget["exhausted"]:
            raise ValueError(f"synthetic budget {budget}")
        p, info = t.decide(sample, ref, np.array([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0]))
        states = t.pending[2]
        atoms = []
        installs = []
        xyz = a.matrix10(p.reference_path)
        require(np.allclose(xyz[0], ref), "continuity")
        for atom in range(10):
            start = step + 25 * atom
            now = start * 0.002
            if atom in (0, 7):
                source = round(now, 9)
                wire_seq += 1
                doc = packet(a, p.preview(atom), source, wire_seq)
                a.bind_packet(
                    doc,
                    episode="offline",
                    sequence=wire_seq - 1,
                    now=source,
                    trajectory_type=a.planner.TaskTrajectory,
                    ee=a.planner.Pose.from_state(pose(a, tcp)),
                    base=None,
                )
                installs.append(
                    dict(
                        atom=atom,
                        source_s=source,
                        seq=wire_seq,
                        count=len(doc["ee"]["waypoints"]),
                        endpoint=doc["ee"]["waypoints"][-1],
                    )
                )
            live = a.require_live_window(source, now, 25)
            finger_source = now
            # Synthetic measurements. Contact and object height are input schedules.
            end = start + 25
            measured = tcp.copy()
            measured[:3, 3] += follow * (xyz[atom + 1, :3, 3] - ref[:3, 3])
            pads = t.close_start is not None and end - t.close_start >= 1000
            force = 0.08 if pads else 0.0
            grasped = grasp(force, force, -1, 0, (0.014, 0.014))
            if grasped and epoch is None:
                epoch = end
            rise = min(0.024, (end - epoch) * 0.002 * 0.005) if epoch is not None else 0.0
            obj = cube.copy()
            obj[2, 3] += rise
            score = contact.observe(end, grasped, rise)
            atoms.append(
                dict(
                    atom=atom,
                    start_step=start,
                    end_step=end,
                    source_s=source,
                    expiry_margin_s=live["expiry_margin_s"],
                    hand_sequence=128 + i * 10 + atom,
                    hand_source_s=finger_source,
                    hand_deadline_s=finger_source + 0.4,
                    hand_m=float(0.044 * p.reference_path[atom, 9]),
                    installed_start=pose(a, xyz[atom]),
                    nominal_end=pose(a, xyz[atom + 1]),
                    actual_synthetic_end=pose(a, measured),
                    input_grasp=grasped,
                    input_rise_m=rise,
                    predicate=score,
                )
            )
        step += 250
        next_ref = t.commit(p, step)
        require(
            np.allclose(next_ref, xyz[10])
            and np.array_equal(t.velocity, states[10][0])
            and np.array_equal(t.inner_velocity, states[10][1]),
            "boundary",
        )
        yield dict(
            source="SYNTHETIC",
            series=condition,
            follow=follow,
            query=i,
            step=step - 250,
            actual=pose(a, tcp),
            reference=pose(a, ref),
            object_input=pose(a, sample["object_pose"]),
            stage=t.stage,
            goal=info["privileged_goal"],
            clock=budget,
            desired=p.desired_path.tolist(),
            installed=p.reference_path.tolist(),
            accepted=None,
            actual_native=None,
            rows={
                str(j): dict(
                    time_s=0.05 * j, pose=pose(a, xyz[j]), filters=np.asarray(states[j]).tolist()
                )
                for j in (0, 9, 10, 39)
            },
            installs=installs,
            atoms=atoms,
            commit=pose(a, next_ref),
            next_observed=pose(a, measured),
            synthetic_predicate=score,
            native_score="NA",
        )
        if contact.passed:
            return
        ref, tcp = next_ref, measured
    raise ValueError("synthetic timeout")


def experiments(out):
    a = load()
    cfg = read(AUTH / "SYS0_R10_FIXTURES.json")
    fixtures(out, a, cfg["reference_binding"])
    increment(out, a, cfg["translation_transport_only"])
    clock_tests(out, a, cfg["clock"])
    effects(out, a, cfg["stage"])
    report = []
    with (out / "cycles.jsonl").open("x") as f:
        for name, follow in [("F1", 1.0), ("F1", 0.7), ("F2", 0.7)]:
            for rec in rollout(a, follow, name):
                f.write(canonical(rec) + "\n")
                report.append(
                    dict(
                        series=name,
                        follow=follow,
                        query=rec["query"],
                        stage=rec["stage"],
                        elapsed_s=(rec["step"] - a.START) * 0.002,
                        measured_z_mm=rec["actual"][2] * 1000,
                        ref_z_mm=rec["reference"][2] * 1000,
                        next_z_mm=rec["next_observed"][2] * 1000,
                        p9_z_mm=rec["rows"]["9"]["pose"][2] * 1000,
                        p10_z_mm=rec["commit"][2] * 1000,
                        h39_z_mm=rec["rows"]["39"]["pose"][2] * 1000,
                        finger_mm=rec["atoms"][0]["hand_m"] * 1000,
                        source="SYNTHETIC",
                        score=rec["synthetic_predicate"],
                    )
                )
    rows(out / "cycles.csv", report)
    return f"{len(report)} synthetic decisions. Original numerical code, no execution."
