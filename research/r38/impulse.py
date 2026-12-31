"""Read-only alignment of completed placements to the delivered B wrench."""

import json
import math
import sys
from pathlib import Path

import numpy as np

from reports.r37.supplement import audit_contact, contact, overlap
from research.r36_j1_results import measure
from research.r36_j1_results.review.geometry import Geometry
from research.r37.records import check, csvfile, data, rows, sha

from .design import REPORT, matrix, target
from .recount import DONE


def read(c, raw, a, w, v, ends):
    """No regrasp is part of a passive response. Window indexes are exclusive ends."""
    anchor, on, off, limit = (
        int(w[f"{k}_ms"]) // 2 for k in ("anchor", "on", "off", "passive_end")
    )
    detached = int(a["detach_ms"]) // 2
    verified = int(v["tick"]) * 5
    goal = next(xy for k, xy in reversed(measure.goals(c["template"])) if k <= on)
    check(
        a["open_ms"] == w["anchor_ms"]
        and a["valid_release"] == "1"
        and a["cutoff_ms"] == w["passive_end_ms"]
        and anchor < detached < on < off < on + 100 < verified < limit <= 21000
        and off - on == int(w["actual_steps"]) == int(w["configured_steps"])
        and int(w["configured_offset"]) == on - anchor
        and w["release_goal_version"] == w["onset_goal_version"]
        and w["kind"] == "WRENCH"
        and w["body"] == "target_cube",
        "event or activation alignment",
    )
    s = raw[:limit]
    xy = 1000 * s[:, 49:51]
    errors = np.linalg.norm(xy - np.array(goal) * 1000, axis=1)
    speed = np.linalg.norm(s[:, 56:59], axis=1) * 1000
    pad = s[:, 59] != 0
    b = (s[:, 61].astype(int) & 4) != 0
    clear = b & ~pad & (speed < 15) & (errors <= 15)
    loss, touch = measure.first(~b, on, off), measure.first(pad, on, off)
    check(
        measure.ms(loss) == int(w["b_loss_during_ms"])
        and measure.ms(touch) == int(w["repad_during_ms"])
        and abs(errors[verified] - float(v["real_xy_mm"])) < 1e-8,
        "response not reproduced",
    )
    settled = np.flatnonzero(
        np.convolve(clear[detached:on].astype(int), np.ones(100, dtype=int), "valid") == 100
    )
    first = detached + 100 + int(settled[0]) if len(settled) else None
    check(
        first == next((lo for lo, hi in ends if detached < lo <= on), None)
        and any(lo <= on < hi for lo, hi in ends) == bool(clear[on - 100 : on].all()),
        "window disagreement",
    )

    # Local +Z versus the vertical line, insensitive to the sign of the quaternion.
    def tilt(k):
        q = s[k, 52:56]
        check(abs(np.linalg.norm(q) - 1) < 1e-6, "orientation")
        return math.degrees(math.acos(min(1.0, abs(1 - 2 * (q[1] ** 2 + q[2] ** 2)))))

    # Mean windows give a less sample-sensitive description than an instantaneous impulse.
    def v_y(i):
        return 1000 * float(np.mean(s[i : i + 10, 57]))

    return dict(
        **{k: c[k] for k in ("stage", "block_id", "arm", "template", "delay_ms", "run_id")},
        open_ms=2 * anchor,
        detach_ms=2 * detached,
        supported_at_detach=bool(b[detached]),
        first_settled_end_ms=measure.ms(first),
        on_ms=2 * on,
        off_ms=2 * off,
        offset_ms=2 * (on - anchor),
        nominal_y_Ns=float(w["nominal_y_Ns"]),
        cut_ms=2 * limit,
        settled_before_wrench=bool(clear[on - 100 : on].all()),
        speed_peak_last_200_mm_s=float(max(speed[on - 100 : on])),
        xy_peak_last_200_mm=float(max(errors[on - 100 : on])),
        support_lost_last_200_ms=2 * int(sum(~b[on - 100 : on])),
        pad_last_200_ms=2 * int(sum(pad[on - 100 : on])),
        pad_earlier=bool(pad[detached:on].any()),
        onset_pad=int(s[on, 59]),
        onset_supported=bool(b[on]),
        b_loss_lag_ms=measure.ms(loss - on),
        passive_retouch_lag_ms=measure.ms(touch - on),
        passive_in_force_ms=2 * int(sum(pad[on:off])),
        support_at_touch=bool(b[touch]),
        pad_mask_first=int(s[touch, 59]),
        pad_normal_Ns=0.002 * float(sum(s[on:off, 60])),
        y_speed_in_mm_s=v_y(touch - 10),
        y_speed_out_mm_s=v_y(touch + 1),
        drift_to_force_mm=math.dist(xy[detached], xy[on]),
        onset_error_mm=errors[on],
        at_touch_error_mm=errors[touch],
        end_force_error_mm=errors[off],
        after_200ms_error_mm=errors[on + 100],
        after_200ms_motion_mm=math.dist(xy[on + 100], xy[on]),
        tilt_on_deg=tilt(on),
        tilt_verify_deg=tilt(verified),
        verified_ms=verified * 2,
        verify_error_mm=errors[verified],
        verify_kind=v["kind"],
        b_close_after_ms=None if v["close_ms"] == "NA" else int(v["close_ms"]) - 2 * on,
        at42=v["at42"],
    )


def alignment(geom, p, c, raw, row):
    """A step's contact is cached in the next state row. Keep the original readout too."""
    label = dict(
        name=c["run_id"],
        group=c["stage"],
        arm=c["arm"],
        block=c["block_id"],
        template=c["template"],
    )
    ori = c["origin_step"]
    case, _, load = contact.census(label, p, c, raw, ori)
    post = raw[ori:]
    values = contact.samples(label, post, load)
    steps = audit_contact.parse(values, case)
    details, _, _ = audit_contact.account(case, steps)
    sep = overlap.geometry(geom, post, load)
    check(
        details["g4_pad_ms"] == row["passive_in_force_ms"]
        and details["g4_pad_on_ms"] == row["passive_retouch_lag_ms"]
        and abs(details["external_y_Ns"] - row["nominal_y_Ns"]) < 1e-12,
        "step alignment",
    )
    miss = {}
    for off in (0, 1):
        for name, key, m in [
            ("left", "pad", 1),
            ("right", "pad", 2),
            ("b", "surface", 4),
            ("a", "surface", 1),
            ("floor", "surface", 2),
        ]:
            coded = np.array([bool(int(v[key + str(off)]) & m) for v in values])
            n = int(np.count_nonzero((sep[name + "_sep_mm"] <= 0) != coded))
            if off:
                check(n == 0, "unaligned pose")
            elif name in ("left", "right", "b"):
                miss[name + "_raw_mismatch_steps"] = n
    b_loss = next(x for x in steps if not (int(x["surface1"]) & 4))
    touched = next(x for x in steps if x["pad1"])
    empty = [x for x in steps if not x["surface1"] and not x["pad1"]]
    first = int(touched["rel_ms"]) // 2
    check(
        b_loss["rel_ms"] + 2 == row["b_loss_lag_ms"]
        and touched["rel_ms"] + 2 == row["passive_retouch_lag_ms"],
        "shift",
    )
    end = load[2]
    # At most the following 500 ms. No active close may intrude.
    check(end + 250 < load[4], "early next close")
    return dict(
        **miss,
        aligned_steps=len(steps),
        aligned_b_loss_ms=int(b_loss["rel_ms"]),
        aligned_retouch_ms=int(touched["rel_ms"]),
        aligned_b_at_touch=bool(int(touched["surface1"]) & 4),
        aligned_pad_ms=details["aligned_pad_ms"],
        aligned_pad_normal_Ns=details["pad_normal_Ns"],
        tcp_above_on_mm=sep["site_z_minus_cube_mm"][0],
        tcp_above_touch_mm=sep["site_z_minus_cube_mm"][first],
        first_side_gap_mm=sep[("left" if touched["pad1"] == 1 else "right") + "_sep_mm"][first],
        dy_force_mm=details["dy_mm"],
        vy_end_mm_s=1000 * details["vy_after"],
        dy_to_500_after_end_mm=1000 * (post[end + 250, 50] - post[load[1], 50]),
        y_remainder_Ns=details["unassigned_y_Ns"],
        free_steps=len(empty),
        max_free_y_residual_Ns=max((abs(x["rest"]) for x in empty), default=None),
        max_free_z_residual_m_s=max((x["gravity_err"] for x in empty), default=None),
        signed_contact_closure=details["signed_contact_closure"],
    )


def table():
    check(
        contact.assumptions()["scene"]
        == data(REPORT / "build.json")["proof"]["original"]["scene_two_station.xml"],
        "scene",
    )
    geom = Geometry(contact.SCENE)
    ver = rows(REPORT / "verification.csv")
    for stage in DONE:
        root = target(stage)
        g = REPORT / "groups" / stage
        waves = rows(g / "waves.csv")
        attempts = rows(g / "attempts.csv")
        decisions = [json.loads(x) for x in (g / "decisions.jsonl").read_text().splitlines()]
        for c, r, d in zip(matrix(stage), rows(g / "ledger.csv"), decisions, strict=False):
            rid = c["run_id"]
            check(rid == r["run_id"] == d["run_id"], "identity")
            if r["finished"] != "1":
                continue
            chk = root / f"checked-{c['order']:03d}.json"
            p = root / rid
            check(
                sha(chk) == r["checked_sha"]
                and sha(p / "states.bin") == data(chk)["files"]["states.bin"],
                "binding",
            )
            (w,) = [x for x in waves if x["run_id"] == rid and x["trigger"] == "release_b"]
            (a,) = [x for x in attempts if x["run_id"] == rid and x["open_ms"] == w["anchor_ms"]]
            (v,) = [
                x
                for x in ver
                if x["stage"] == stage and x["order"] == str(c["order"]) and x["event"] == "1"
            ]
            raw = measure.states(p)
            row = read(c, raw[c["origin_step"] :], a, w, v, d["windows"])
            yield dict(row, **alignment(geom, p, c, raw, row))


if __name__ == "__main__":
    csvfile(Path(sys.argv[1]), list(table()))
