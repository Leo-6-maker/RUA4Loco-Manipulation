"""Post-hoc S2. Evidence about holding and real losses before intentional opening."""

from itertools import groupby

import numpy as np

from research.r37.records import check, rows

from .rules import hold_hints

LABELS = ("H26", "W30", "T3")


def public(frames, t, boundary):
    return [
        [i, f.width, f.force, f.z, f.support]
        for i in range(max(boundary, t - 2), t + 1)
        if (f := frames.get(i)) is not None
    ]


def flags(s):
    pads = s[:, 59]
    support = s[:, 61]
    held = (pads == 3) & (support == 0)
    high = held & (s[:, 51] >= 0.58)
    fallen = (pads == 0) & (support != 0)
    strict = np.zeros_like(fallen)
    if len(s) >= 25:
        strict[24:] = np.convolve(fallen.astype(int), np.ones(25, int), "valid") == 25
    return held, high, fallen, strict


def drop_checks(tag, trace, actions, frames, s):
    held, high, fallen, strict = flags(s)
    checks = []
    for j, ((start, phase), (t, nxt)) in enumerate(zip(trace, trace[1:], strict=False)):
        if (
            phase not in ("LIFT", "CHECK_ALIGN_B", "WALK_EXEC", "RECOVER_WAIT_DROP")
            or nxt == "SAFETY_STOP"
        ):
            continue
        if phase == "WALK_EXEC" and (not j or trace[j - 1][1] not in ("LIFT", "CHECK_ALIGN_B")):
            continue
        check(t in frames and frames[t].selected, "hold transition not selected")
        history = public(frames, t, 0)
        hints = hold_hints(history)
        f = frames[t]
        check(hints[0] == str(int(f.pads == 3)), "different active pad sensor")
        if phase in ("LIFT", "CHECK_ALIGN_B"):
            cut = 560 if phase == "LIFT" else 555
            check((nxt == "RECOVER_WAIT_DROP") == (not f.pads or f.z < cut), "hold decision")
        reason = next(
            (q.get("reason") for q in actions if q["tick"] == t and q["point"] == "refusal"), None
        )
        k = t * 5
        # The suffix is a separate actual-history witness, never a classification input.
        below = np.flatnonzero(s[k:, 51] < 0.58)
        head = tag | dict(
            tick=t,
            entered=start,
            phase=phase,
            exit=nxt,
            point="settle" if phase == "RECOVER_WAIT_DROP" else "detector",
            branch_loss=nxt == "RECOVER_WAIT_DROP",
            reason=reason,
            late=t >= 4200,
            source=f.source,
            signals=history,
            **dict(zip(LABELS, hints, strict=True)),
        )
        check(k < len(s), "time beyond prefix")
        checks.append(
            dict(
                head,
                pads=int(s[k, 59]),
                support=int(s[k, 61]),
                z_mm=1000 * s[k, 51],
                held=held[k].item(),
                held_high=high[k].item(),
                unheld_supported=fallen[k].item(),
                strict_unheld=strict[k].item(),
                until_ms=len(s) * 2,
                dual_through_end=bool((s[k:, 59] == 3).all()),
                free_through_end=bool((s[k:, 61] == 0).all()),
                high_through_end=bool(high[k:].all()),
                minimum_z_mm=1000 * s[k:, 51].min(),
                first_below_ms=2 * (k + int(below[0])) if len(below) else None,
                end_z_mm=1000 * s[-1, 51],
            )
        )
    return checks


def first(mask):
    at = np.flatnonzero(mask)
    return int(at[0]) if len(at) else None


def held_paths(tag, p, trace, frames, s, ori):
    """Cold record references, not filtered by eventual task or safety label.

    Each segment begins at the first actual accepted upward lift after a
    close. Exclude the next jaw event and its suffix. A contact interruption
    preceded by a dual unsupported lift is distinct from failing to acquire.
    """
    grip = [
        (int(q["step"]) - ori, float(q["grip"]))
        for q in rows(p / "events.csv")
        if q["event"] == "grip"
    ]
    issued = [
        (int(q["step"]) - ori, float(q["dz"]))
        for q in rows(p / "events.csv")
        if q["event"] == "submit"
    ]
    held, high, fallen, strict = flags(s)
    segments = []
    runs = []
    evidence = []
    for j, (start, phase) in enumerate(trace):
        if phase not in ("LIFT", "REGRASP_B_LIFT"):
            continue
        k = 5 * start
        prior = [a for a, v in grip if a <= k and v < 0.020]
        check(bool(prior), "lift before closing")
        close = prior[-1]
        end = min([a for a, v in grip if a > close] + [len(s), 21000])
        finish = trace[j + 1][0] * 5 if j + 1 < len(trace) else len(s)
        candidates = [a for a, dz in issued if k <= a < min(end, finish + 1) and dz > 0]
        rec = dict(
            name=tag["name"],
            group=tag["group"],
            arm=tag["arm"],
            template=tag["template"],
            phase=phase,
            close_ms=2 * close,
            until_ms=2 * end,
        )
        if not candidates:
            segments.append(dict(rec, status="no_in_budget_up_command", observed=0))
            continue
        i = candidates[0]
        sub = range((i + 4) // 5, (end + 4) // 5)
        first_high = first(high[i:end])
        first_air = first(held[i:end])
        label = (
            "never_suspended"
            if first_air is None
            else "below_lift"
            if first_high is None
            else "lifted"
        )
        mark = None if first_air is None else i + first_air
        loss = first(fallen[mark:end]) if mark is not None else None
        loss_at = None if loss is None else mark + loss
        strict_idx = first(strict[mark:end]) if mark is not None else None
        confirmed = None if strict_idx is None else mark + strict_idx
        seq = []
        for t in sub:
            prefix = public(frames, t, (close + 4) // 5)
            hints = hold_hints(prefix) if t in frames else ("NA",) * 3
            j0 = 5 * t
            state = (
                "high"
                if high[j0]
                else "dual"
                if held[j0]
                else "strict"
                if strict[j0]
                else "supported"
                if fallen[j0]
                else "loaded_pad"
                if s[j0, 61]
                else "single_air"
                if s[j0, 59]
                else "unheld_air"
            )
            received = t in frames
            sel = received and frames[t].selected
            table = int(s[j0, 61]) if fallen[j0] else 0
            post = int(mark is not None and j0 >= mark)
            seq.append((t, (state, *hints, int(received), int(sel), table, post)))

        def tm(step):
            return step * 2 if step is not None else None

        record = dict(
            rec,
            status=label,
            first_up_ms=tm(i),
            observed=len(seq),
            first_dual_air_ms=tm(mark),
            first_lift_ms=tm(i + first_high) if first_high is not None else None,
            first_loss_ms=tm(loss_at),
            confirmed_loss_ms=tm(confirmed),
            actual_loss_surface=int(s[loss_at, 61]) if loss_at is not None else None,
        )
        if loss_at is not None:
            pads_before = np.flatnonzero(s[mark:loss_at, 59] != 0)
            detach = mark + int(pads_before[-1]) + 1
            record.update(
                detach_ms=tm(detach),
                strict_duration_ms=tm(confirmed) - tm(loss_at) if confirmed else None,
                pre_lift_loss=first_high is None or i + first_high >= loss_at,
            )
            for key, idx in zip(LABELS, (1, 2, 3), strict=True):
                first_off = next(
                    (10 * t for t, patt in seq if 5 * t >= detach and patt[idx] == "0"), None
                )
                record[key + "_off_after_detach_ms"] = (
                    first_off - tm(detach) if first_off is not None else None
                )
                record[key + "_kept_no_pad"] = sum(
                    5 * t >= detach and s[5 * t, 59] == 0 and pat[idx] == "1" for t, pat in seq
                )
        for label_name, idx in zip(LABELS, (1, 2, 3), strict=True):
            retained = [
                t
                for t, pat in seq
                if pat[0] in ("strict", "supported") and pat[-1] and pat[idx] == "1"
            ]
            record[label_name + "_retained_ticks"] = len(retained)
            record[label_name + "_strict_retained_ticks"] = sum(
                pat[0] == "strict" and pat[-1] and pat[idx] == "1" for _, pat in seq
            )
            first_clear = next(
                (
                    10 * t
                    for t, pat in seq
                    if loss_at is not None
                    and 5 * t >= loss_at
                    and pat[idx] == "0"
                    and pat[0] in ("strict", "supported")
                ),
                None,
            )
            record[label_name + "_cleared_in_ms"] = (
                first_clear - tm(loss_at) if first_clear is not None else None
            )
        segments.append(record)
        for pat, rs in groupby(seq, key=lambda x: x[1]):
            a = list(rs)
            runs.append(
                dict(
                    name=tag["name"],
                    close_ms=2 * close,
                    start_tick=a[0][0],
                    until_tick=a[-1][0] + 1,
                    state=pat[0],
                    H26=pat[1],
                    W30=pat[2],
                    T3=pat[3],
                    published=pat[4],
                    selected=pat[5],
                    unheld_surface=pat[6],
                    after_suspended=pat[7],
                )
            )
        # Keep onset, any possible false retention and the physical transition, not just positive cases.
        targets = set()
        for at in (loss_at, confirmed, detach if loss_at is not None else None):
            if at is not None:
                targets.update(range(max(0, at // 5 - 3), at // 5 + 5))
        for t, pat in seq:
            if t in targets or (pat[-1] and pat[0] in ("supported", "strict") and "1" in pat[1:4]):
                f = frames.get(t)
                evidence.append(
                    dict(
                        name=tag["name"],
                        close_ms=2 * close,
                        tick=t,
                        state=pat[0],
                        selected=pat[5],
                        source=f.source if f else None,
                        signals=public(frames, t, (close + 4) // 5),
                        H26=pat[1],
                        W30=pat[2],
                        T3=pat[3],
                        pads=int(s[5 * t, 59]),
                        support=int(s[5 * t, 61]),
                        z_mm=1000 * s[5 * t, 51],
                    )
                )
    return segments, runs, evidence
