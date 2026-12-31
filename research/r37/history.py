"""Read-only cross-checks of frozen J1 evidence. Results are new, never patches."""

from __future__ import annotations

import argparse
import os
import shutil
import tempfile
from copy import copy
from dataclasses import asdict, replace
from pathlib import Path

from research.r35b.b13_evidence import restore
from research.r36_j1_results import measure
from research.r36_j1_results.review.geometry import Geometry
from research.r36_joint.lock import plugin
from research.r36b.allocation import allocations, goal_history
from research.r36b.g1 import grade
from research.r36b.g1 import join as original

from .join import clocks, contact_audit, protective_prefix
from .records import check, data, digest, save, sha
from .retreat import SCENE, independent, wrist
from .terminal import link_event, prefix_terminal


def blind_history(root):
    geometry = Geometry(SCENE)
    results = []
    with tempfile.TemporaryDirectory() as d:
        for c in allocations()[:22]:
            source = root / c["run_id"]
            target = Path(d) / str(c["order"])
            origin = c["origin_step"]
            code = data(source / "termination.json")["exit_code"]
            p = grade.freeze_physical(
                source, target, goal_history(c["template"]), origin, exit_code=code
            )
            check(digest(p) == digest(data(source / "physical.json")), "different anonymous score")
            readout = independent(source, c["template"], origin, code, p)
            x = measure.states(source)[origin:]
            sample = x[::233]
            analytic = [geometry.wrist(r[15:18], r[18:27].reshape(3, 3))[0] for r in sample]
            delta = float(max(abs(wrist(sample) - analytic)))
            check(delta < 2e-8, "wrist reconstruction")
            results.append(
                dict(
                    order=c["order"],
                    inputs=digest(p["sources"]),
                    physical=sha(target),
                    check=digest(readout),
                    at42=p["at42"],
                    safe=p["safe"],
                    attempts=len(readout["attempts"]),
                    checked_wrist_samples=len(sample),
                    max_disagreement_mm=delta,
                    **readout["exit"],
                )
            )
    check([r["at42"] for r in results] == [True] * 21 + [False], "legacy primary disagreement")
    return results


def alarm(root):
    c = allocations()[21]
    origin = c["origin_step"]
    source = root / c["run_id"]
    p = data(source / "physical.json")
    record = data(source / "record.json")
    # Original join may create an output on success. Use a disposable copy.
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / source.name
        shutil.copytree(source, d)
        try:
            original.verify(d, c, p, h2=plugin(c))
        except ValueError as e:
            old = str(e)
        else:
            raise ValueError("original failure not reproduced")
    check(
        old == "unbound termination"
        and data(source / "grade.json")["errors"] == ["ValueError: " + old],
        "different original failure",
    )
    s = restore(source, record)
    stamp = prefix_terminal(s, record, origin, legacy=True)
    link_event(source, p, stamp, s, 2)
    audit, cmd = protective_prefix(source, s, c, stamp)
    commands = [
        clocks(c, x, s.checks[x["cid"]], y) for x, y in zip(cmd, audit["first_drive"], strict=True)
    ]
    contact = contact_audit(source, p, c, stamp=stamp)
    check(
        len(commands) == 110 and audit["frames"] == 3777 and stamp.active_id == 1110,
        "alarm prefix not reproduced",
    )
    caught = []

    def reject(name, fn):
        try:
            fn()
        except (ValueError, TypeError, IndexError, KeyError):
            caught.append(name)
            return
        raise ValueError(name + " was accepted")

    temp = dict(record, terminal=asdict(stamp))
    check(prefix_terminal(s, temp, origin) == stamp, "reconstruction")
    for key in (
        "task_id",
        "session_id",
        "kind",
        "epoch",
        "visible_ns",
        "arrival_ns",
        "packet_ns",
        "active_id",
        "step",
        "tick",
        "frame_sha256",
    ):
        invalid = dict(temp, terminal=dict(temp["terminal"], **{key: "bad"}))
        reject("wrong_" + key, lambda invalid=invalid: prefix_terminal(s, invalid, origin))
    for key in ("step", "tick", "epoch", "active_id"):
        altered = replace(stamp, **{key: getattr(stamp, key) + 1})
        reject("physical_" + key, lambda altered=altered: link_event(source, p, altered, s, 2))
    reject("wrong_exit", lambda: link_event(source, p, stamp, s, 0))
    reject("false_physics", lambda: link_event(source, dict(p, at42=True), stamp, s, 2))
    reject(
        "late_observation",
        lambda: prefix_terminal(s, dict(temp, export_ns=stamp.visible_ns), origin),
    )
    reject(
        "success",
        lambda: prefix_terminal(
            s, dict(temp, online=dict(temp["online"], effect_verified=True)), origin
        ),
    )
    for name in ("duplicate", "reorder", "write_after_protection", "interruption"):
        changed = copy(s)
        if name == "duplicate":
            changed.rows = [*s.rows, s.rows[-1]]
            changed.visibility_ns = [*s.visibility_ns, stamp.visible_ns + 1]
        elif name == "reorder":
            changed.rows = [*s.rows[:-2], s.rows[-1], s.rows[-2]]
        elif name == "interruption":
            changed.terminal_ns = stamp.visible_ns
            changed.terminal_cause = "FrameError"
        else:
            changed.sent = {
                **s.sent,
                1111: dict(send_ns=stamp.packet_ns + 1, end_ns=stamp.packet_ns + 2),
            }
        reject(name, lambda changed=changed: prefix_terminal(changed, temp, origin))
    return dict(
        original_error=old,
        record=sha(source / "record.json"),
        observations=sha(source / "feed.bin"),
        events=sha(source / "events.csv"),
        cause="safety_stop:table_collision",
        packet_digest=stamp.frame_sha256,
        step=stamp.step,
        epoch=stamp.epoch,
        active_id=stamp.active_id,
        tick=stamp.tick,
        extra_ms=2 * ((stamp.step - origin) % 5),
        causal_digest=digest(commands),
        verified_prefix=audit["frames"],
        commands=len(commands),
        last_drive=commands[-1]["first_drive_step"],
        contacts=digest(contact),
        rejected=caught,
        physical=p["at42"],
        legacy_settlement=data(source / "grade.json")["outcome"]["full_acceptance"],
    )


def main():
    a = argparse.ArgumentParser()
    a.add_argument("output", type=Path)
    ns = a.parse_args()
    root = Path(os.environ["RAW"])
    save(ns.output, dict(terminal=alarm(root), blind=blind_history(root)))


if __name__ == "__main__":
    main()
