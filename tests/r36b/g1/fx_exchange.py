"""Replay only the pinned, data-only A v2 fixtures through frozen R34 and Common.

No checkout of A, imported A code, controller socket, command dispatch or
simulator. A nonzero op is the counterfactual packet at which replay ends.
"""

import hashlib
import json
import math
import struct
import subprocess
import sys
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
from research.r35b.b2.intake import require  # noqa: E402
from research.r35b.b2.provider import PINS, _pinned  # noqa: E402
from research.r35b.b13_policy import _state  # noqa: E402
from research.r36b.g1.probes import probe_plugin, state  # noqa: E402
from research.r36b.g1.provider import Common  # noqa: E402
from rua.harness.mobile import MobileRequest  # noqa: E402

SOURCE = "7ec92c197b47bd41699c828b6f3c361c1512c243"
BLOB = "4405b428586acd17b40e8a0d4f509fb45c85e66b"
DIGEST = "32699ec03a0f23bf96ab06ada08ce0e471ee8dea6717671ccc80f087bc5b1d33"


def pinned(commit, filename, blob, digest):
    path = f"{commit}:reports/r36a/g1/{filename}"
    git = ["git", "--no-replace-objects"]
    actual = (
        subprocess.check_output([*git, "rev-parse", "--verify", path], cwd=ROOT).decode().strip()
    )
    require(actual == blob, "foreign Git blob")
    raw = subprocess.check_output([*git, "cat-file", "blob", actual], cwd=ROOT)
    require(hashlib.sha256(raw).hexdigest() == digest, "changed fixture bytes")
    return json.loads(raw)


def start(case, kind):
    initial = case["initial_state"]
    first = case["frames"][0]
    t = first["tick"]
    goal = tuple(case["goal_xy"])
    require(
        case["origin_step"] == (2300 + case["shift"]) * 5 // 2
        and case["goal_version"] == 1
        and case["station_b_yaw_rad"] == 0
        and initial["last_cmd_tick"] < t,
        "fixture binding",
    )
    model = Common(
        MobileRequest("public", goal_xy=goal), kind, h2=probe_plugin() if kind == "H2" else None
    )
    reference = _pinned("policies34").EqualSkillDecisionController(
        dict(arm="H1" if kind == "H2" else kind, slot_b_xy=goal, duration_ticks=4200), 0
    )
    reference.max_recoveries = 3
    for m in [model._model, reference]:
        m._go(initial["phase"], initial["phase_enter_tick"])
        m.last_cmd_tick = initial["last_cmd_tick"]
        m.cid = initial["cid"]
        m.sub_iters = initial["sub_iters"]
        m.recovery_attempts = initial["attempts"]
    require(_state(model._model) == _state(reference), "different starting state")
    epoch = initial["epoch"]
    require(
        initial["previous"] == [initial["cid"], 1, epoch, "applied"]
        and initial["last_observed_active"][:2] == [initial["cid"], epoch],
        "prior event",
    )
    # Only the weaker synthetic "sent" and visible active ID can enter
    # the interface. A supplies no prior start XY or reference XY, so do
    # not fill them with the current pose or claim a measured first drive.
    model._previous = (*initial["previous"][:3], "sent")
    model._selected = tuple(initial["last_observed_active"])
    model._last = (initial["last_cmd_tick"], 0.0, epoch)
    model._selected_at = initial["last_cmd_tick"]
    scope = (epoch, 1, 0)
    history = initial["initial_d2_history"]
    for sample in history:
        require(
            sample["vision_usable"]
            and sample["vision_last_update_tick"] == sample["tick"] < t
            and sample["last_cmd_tick"] == initial["last_cmd_tick"],
            "history clock",
        )
        projection = [None] * 38
        projection[33:36] = sample["obj_vel_ms"]
        projection[37] = sample["obj_support_est"]
        model.sources.push(
            SimpleNamespace(
                tick=sample["tick"],
                source_tick=sample["vision_source_tick"],
                row=projection,
                dropped=False,
                missing=False,
                gap=0,
            ),
            scope,
        )
    if not history and not first["vision_usable"]:
        # FX04 starts on a held image. Only its source and publication
        # clocks are known, not any earlier frame or stability streak.
        model.sources._last = first["vision_source_tick"]
        model.sources._published = first["vision_last_update_tick"]
    return model, reference


def branch(case, kind):
    model, ref = start(case, kind)
    trace = []
    for frame in case["frames"]:
        t = frame["tick"]
        s = frame["vision_source_tick"]
        u = frame["vision_last_update_tick"]
        row = tuple(frame["row"])
        require(
            len(row) == 52
            and row[0] == t
            and row[1] == row[2]
            and math.isclose(
                row[1], (case["origin_step"] + 5 * t) * 0.002, rel_tol=0, abs_tol=1e-12
            )
            and row[5] == case["initial_state"]["epoch"]
            and row[4] == 2
            and not row[29]
            and 0 <= s == u - 3 <= u <= t < 4200
            and frame["vision_usable"] is (t == u),
            "fixture observation",
        )
        gap = t - model.sources.history[-1].tick - 1 if model.sources.history else 0
        visible = SimpleNamespace(
            tick=t,
            source_tick=s,
            row=row,
            vision_age_ms=10.0 * (t - s),
            dropped=t != u,
            missing=False,
            gap=gap,
            protected=False,
            arrival_ns=0,
        )
        sample = model.ingest(visible, case["goal_version"])
        require(sample.published == u, "publication age")
        p = model.propose(
            row,
            goal_xy=tuple(case["goal_xy"]),
            goal_version=case["goal_version"],
            vision_tick=s,
            vision_age_ms=visible.vision_age_ms,
        )
        before = state(ref)
        packet = tuple(ref.step(row))
        staged = model._pending[1]
        require(
            struct.pack("<12d", *p.packet) == struct.pack("<12d", *packet)
            and p.phase == ref.phase
            and p.epoch == row[5]
            and p.goal_version == case["goal_version"]
            and list(p.goal_xy) == case["goal_xy"]
            and _state(ref) == _state(staged)
            and p.cid == (int(packet[1]) if packet[0] else None),
            f"{case['fixture_id']}/{kind}/{t}: frozen mismatch",
        )
        trace.append(
            dict(
                tick=t,
                before=before,
                after=state(ref),
                epoch=p.epoch,
                goal_version=p.goal_version,
                packet=p.packet,
                command_id=p.cid,
                source_tick=s,
                publication_tick=u,
                stable_count=sample.streak,
                time_error_s=row[1] - (case["origin_step"] + 5 * t) * 0.002,
                controller_sha256=_state(staged),
            )
        )
        if p.packet[0] or p.phase in ("DONE", "ABORTED"):
            return trace
        # Commit only the idle state change. A real packet has no
        # acknowledgement in these CPU fixtures.
        model.commit(p)
    raise ValueError(f"{case['fixture_id']}/{kind}: tape ended before first packet")


def counterexamples(cases):
    """Alter isolated copies. In particular a change of FSM state is not a packet."""
    negative = {}
    wrong_time, short, old_source = deepcopy(cases[:3])
    wrong_time["origin_step"] += 5
    short["frames"] = short["frames"][:1]
    old_source["frames"][0]["vision_last_update_tick"] += 1
    for label, case in (
        ("foreign_origin", wrong_time),
        ("empty_transition_as_packet", short),
        ("incorrect_publication", old_source),
    ):
        try:
            branch(case, "H1")
        except ValueError as exc:
            negative[label] = str(exc)
        else:
            raise ValueError(f"accepted {label}")
    return negative


def proof():
    data = pinned(SOURCE, "inputs.json", BLOB, DIGEST)
    require(
        data["schema_version"] == "r36a_g1_inputs_v2"
        and data["contract_version"] == 2
        and data["physical_authorized"] == 0
        and data["label_free"] is True
        and [c["fixture_id"] for c in data["fixtures"]] == [f"FX{i:02}" for i in range(1, 6)],
        "unexpected v2 fixtures",
    )
    rows = []
    for case in data["fixtures"]:
        branches = {k: branch(case, k) for k in ("B1", "H1", "H2")}
        require(branches["H1"] == branches["H2"], "inheritance mismatch")
        rows.append(
            dict(
                fixture_id=case["fixture_id"],
                B1=branches["B1"],
                H1=branches["H1"],
                H2_forced_inherit=branches["H2"],
                prior_z_only=case["initial_state"]["last_applied_descent"],
            )
        )
    return dict(
        source=SOURCE,
        inputs_git_blob=BLOB,
        inputs_sha256=DIGEST,
        policy_sha256=PINS["policies34"],
        common_sha256=PINS["common34"],
        scope="CPU fixture with H1 forced inheritance. No dispatch or H2 decision validation.",
        input_limits="No prior XY. Z-only history kept outside selector. Held images do not count as fresh.",
        physical_starts=0,
        frames_followed_to="first staged nonempty packet or bounded terminal",
        frozen_equal=2 * len(rows),
        h1_inheritance_equal=len(rows),
        expected_at_source=None,
        synthetic_rejections=counterexamples(data["fixtures"]),
        fixtures=rows,
    )


if __name__ == "__main__":
    print(json.dumps(proof(), allow_nan=False, sort_keys=True, indent=2))
