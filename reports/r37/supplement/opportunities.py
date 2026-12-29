"""Recompute the finite set of observed gate decisions. No executing policy."""

import json
import math

from .audit_contact import near, read, require

ARMS = ("C0", "C1", "C2", "C3")
NA = "NA"
FLAGS = (
    "down",
    "estimate",
    "usable",
    "held",
    "supported",
    "common",
    "negative",
    "bottom_ok",
    "risk",
    "risk_usable",
    "risk_common",
    "eligible",
    "c3_first_reachable",
    "c3_common",
    "c3_actual",
    "acted",
    "bound",
)


def unique(seq, *keys):
    m = {tuple(x[k] for k in keys): x for x in seq}
    require(len(m) == len(seq), "duplicate " + str(keys))
    return m


def reference(v):
    """Recompute bounds from the published poses, orientations and receipts."""
    xyz, site, xyzw, wxyz, goal, ids = (
        json.loads(v[k]) for k in ("xyz", "tcp", "xyzw", "wxyz", "goal", "confirmed_steps")
    )
    require(
        near(math.hypot(*xyzw), 1)
        and near(math.hypot(*wxyz), 1)
        and all(map(math.isfinite, (*site, *xyz, *goal))),
        "bad pose",
    )
    q = dict(xy=1000 * math.dist(xyz[:2], goal), z=1000 * site[2] - 530)
    if v["history_ok"] != "1":
        return q
    require(
        ids
        and ids[-1][0] == int(v["active"])
        and all(
            a is not None and i <= s < a <= int(v["tick"]) and dz < 0 for _, i, s, a, _, dz in ids
        ),
        "unconfirmed",
    )
    x, y, z, w = xyzw
    axis = (1 - 2 * (y * y + z * z), 2 * (x * y + w * z), 2 * (x * z - w * y))
    normal = (2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y))
    wrist = (
        min(
            math.sqrt(
                sum(
                    max(0, abs(1000 * r + (u - 142.4) * a - 0.1057 * b - c) - h) ** 2
                    for r, a, b, c, h in zip(
                        site, axis, normal, (570, 970, 250), (180, 290, 250), strict=True
                    )
                )
            )
            for u in range(0, 91, 3)
        )
        - 31.5
    )
    w, x, y, z = wxyz
    bottom = (
        1000 * xyz[2]
        - 500
        - 36 * (abs(x * z - w * y) + abs(y * z + w * x))
        - 22 * abs(1 - 2 * (x * x + y * y))
    )
    yaw = float(v["yaw"])
    delta = complex(goal[0] - 0.045 - site[0], goal[1] - site[1]) * complex(
        math.cos(yaw), -math.sin(yaw)
    )
    dz = 1.45 * (0.625 - site[2])
    length = math.hypot((2.8 if delta.real >= 0 else 1.8) * delta.real, 2.65 * delta.imag, dz)
    up = 1000 * dz * 0.14 / max(0.14, length)
    signed = math.fsum(i[5] for i in ids)
    loss = 1000 * (site[2] - ids[0][4] - signed)
    q.update(
        progress=1000 * (ids[-1][4] - site[2]),
        bottom=bottom,
        wrist=wrist,
        accumulated_loss=loss,
        retreat=up,
        lower=up + 1000 * float(v["native_dz"]) - loss - 20,
    )
    return q


def classify(v, iters, wait_age):
    """Labels only. No outcome, branch identity or future state is used."""
    t, src = int(v["tick"]), int(v["source"])
    require(
        0 <= src <= t < 4200
        and near(float(v["age_ms"]), 10 * (t - src), 1e-5)
        and int(v["ready"]) == 1,
        "timebase",
    )
    values = reference(v)
    move = v["native_op"] == "1"
    down = move and float(v["native_dz"]) < 0
    known = down and "lower" in values
    negative = known and values["lower"] < 0
    near_object = negative and values["bottom"] <= 5
    risk = near_object and values["lower"] + values["wrist"] <= 20
    usable = known and v["source_ok"] == "1" and 0 <= float(v["age_ms"]) <= 30.000001
    held = usable and v["pad_proxy"] == "3"
    supported = held and v["surface_proxy"] == "4"
    common = supported and abs(values["z"]) <= 15 and values["xy"] <= 15
    release = common and v["stable6"] == "1" and values["xy"] <= 9
    action = "RELEASE" if release else "WAIT" if common and wait_age < 18 else "KEEP"
    rules = dict(
        C0="KEEP",
        C1="RELEASE" if move and iters >= 5 else "KEEP",
        C2=action if usable and values["progress"] <= 2 else "KEEP",
        C3=action if risk else "KEEP",
    )
    gates = dict(
        down=down,
        estimate=known,
        negative=negative,
        bottom_ok=near_object,
        risk=risk,
        usable=usable,
        held=held,
        supported=supported,
        common=common,
        risk_usable=risk and usable,
        risk_common=risk and common,
        eligible=rules["C3"] != "KEEP",
    )
    return values, rules, {k: int(val) for k, val in gates.items()}


def check_values(q, v, vals, flags):
    for k in ("epoch", "placement", "tick", "source", "version", "ready"):
        require(q[k] == v[k], "scope " + k)
    for k in ("xy", "z", "progress", "bottom", "wrist", "accumulated_loss", "retreat", "lower"):
        if k in vals:
            require(near(vals[k], float(q[k]), 2e-7), "recomputation " + k)
        else:
            require(q[k] == NA, "unjustified estimate")
    require(
        (q["move"] == v["native_op"]) and near(float(q["dz_mm"]), 1000 * float(v["native_dz"])),
        "direction",
    )
    require(
        (v["pad_proxy"] == "3") == bool(int(q["dual_proxy"]))
        and (v["surface_proxy"] == "4") == bool(int(q["support_proxy"]))
        and (v["stable6"] == "1") == (int(q["consecutive"]) >= 6),
        "sensor",
    )
    steps = json.loads(v["confirmed_steps"])
    require(
        len(steps) == int(q["sent_before"])
        and sum(x[3] is not None for x in steps) == int(q["confirmed"]),
        "history size",
    )
    if flags["down"]:
        require(int(q["usable"]) == flags["usable"], "eligibility")
    ladder = [
        ("down", "routine_release"),
        ("estimate", "unconfirmed" if steps else "no_previous_step"),
        ("negative", "nonnegative"),
        ("bottom_ok", "bottom"),
        ("risk", "wrist"),
        ("risk_usable", "not_fresh"),
        ("risk_common", "proxy_or_error"),
        ("eligible", "wait_expired"),
    ]
    return next((why for flag, why in ladder if not flags[flag]), "C3_can_change")


def arm_events(seq, commands, opens, placement):
    results = []
    for i, x in enumerate(seq):
        a = x["action"]
        if x["native"] == "RELEASE" and a == "KEEP":
            continue
        if a == "KEEP":
            c = commands[x["order"], x["proposal_cid"]]
            require(
                c["propose"] == x["tick"]
                and c["phase"] == "DESCEND_PLACE"
                and c["state"] == x["state"],
                "motion",
            )
            require(
                (c["drive_ms"] != NA) == (x["rx"] == "submit")
                and (c["accepted"] == "1") == bool(int(x["bound"])),
                "drive",
            )
            continue
        require(
            x["state"] == "idle" and x["proposal_cid"] == NA and x["rx"] == NA,
            "phantom override write",
        )
        after = seq[i + 1] if i + 1 < len(seq) else None
        if a == "WAIT":
            require(
                after
                and after["placement"] == x["placement"]
                and int(after["wait_count"]) == 1 + int(x["wait_count"]),
                "wait accounting",
            )
        rel = placement[x["order"], x["placement"]]
        grip = opens[x["order"], rel["open_ms"]]
        require(
            grip["accepted"] == "1"
            and grip["proxy_ms"] != NA
            and int(grip["propose"]) > int(x["tick"]),
            "separate grip",
        )
        if a == "RELEASE":
            require(not after or after["placement"] != x["placement"], "repeat after release")
        results.append(
            dict(
                name=x["name"],
                block=x["block_id"],
                arm=x["arm"],
                place=x["placement"],
                tick=x["tick"],
                override=a,
                within_step_write=0,
                original_suppressed_mm=x["dz_mm"],
                visible_lower=x["lower"],
                next_d2=after["tick"] if a == "WAIT" else None,
                next_action=after["action"] if a == "WAIT" else None,
                next_cid=after["proposal_cid"] if a == "WAIT" else None,
                open_cid=grip["cid"],
                open_propose=grip["propose"],
                open_write=grip["sent_tick"],
                open_rx=grip["rx_tick"],
                open_proxy_ms=grip["proxy_ms"],
                detach_ms=rel["detach_ms"],
            )
        )
    return results


def opportunity_tables(stage, root):
    p = root.parent / stage
    measures = unique(
        [v for v in read(root / "visible.csv") if v["name"].startswith(stage + "-")], "name", "tick"
    )
    ledger = read(p / "ledger.csv")
    assigned = read(p / "assignments.csv")
    options = read(p / "choices.csv")
    actions = read(p / "commands.csv")
    cmds = unique(actions, "order", "cid")
    attempts = unique(
        [r for r in read(p / "attempts.csv") if r["open_ms"] != NA], "order", "open_ms"
    )
    opens = {
        (z["order"], str(10 * int(z["rx_tick"]))): z
        for z in actions
        if z["rx"] == "grip" and z["phase"] == "RELEASE"
    }
    placement = {
        (x["order"], x["placement"]): attempts[x["order"], x["open_ms"]]
        for x in read(p / "placements.csv")
    }
    prefixes = unique(read(p / "prefixes.csv"), "order", "other")
    tapes = unique(
        [q for q in read(root.parent / "diagnostics/tapes.csv") if q["stage"] == stage],
        "order",
        "candidate",
    )
    snapshots, events, cases = [], [], []
    for a, led in zip(assigned, ledger, strict=True):
        require(
            all(
                a[key] == led[key]
                for key in (
                    "block_id",
                    "order",
                    "arm",
                    "phase",
                    "relative_rl_phase",
                    "template",
                    "shift",
                    "delay_ms",
                )
            ),
            "matrix join",
        )
        order = led["order"]
        name = f"{stage}-{int(order):02d}"
        arm = led["arm"]
        seq = []
        div = {}
        common = None
        windows = {}
        for q in (z for z in options if z["order"] == order):
            require(
                led["started"] == "1" and q["arm"] == arm and q["block_id"] == a["block_id"],
                "wrong assignment",
            )
            v = measures.pop((name, q["tick"]))
            start, count = windows.get(q["placement"], (None, 0))
            elapsed = int(q["tick"]) - start if start is not None else 0
            require(
                int(q["wait_age"]) == elapsed and int(q["wait_count"]) == count and count <= 18,
                "wait epoch",
            )
            vals, rules, bits = classify(v, int(q["iters"]), elapsed)
            reason = check_values(q, v, vals, bits)
            require(rules[arm] == q["action"], "actual label")
            row = dict(
                q,
                name=name,
                phase=a["phase"],
                shift=a["shift"],
                **rules,
                **bits,
                why=reason,
                age_ms=v["age_ms"],
                stream_sha=v["stream_sha"],
                prior_sha=v["decisions_before_sha"],
                native_digest=v["native_digest"],
                choice_sha=v["choice_sha"],
                step_sha=v["step_sha"],
                all_before=int(common is None),
                bound=int(q["rx"] == "submit"),
                acted=int(q["action"] != "KEEP"),
                c3_actual=int(q["action"] != "KEEP" and arm == "C3"),
            )
            for rule in ARMS:
                before = rule not in div
                row["live_" + rule] = int(before)
                if rule == arm:
                    continue
                require(
                    q["prefix_" + rule] == (rules[rule] if before else NA),
                    "future action after fork",
                )
                if before and rules[rule] != q["action"]:
                    div[rule] = (q["tick"], len(seq))
                    require(prefixes[order, rule]["witness"] == v["choice_sha"], "prefix digest")
            if common is None and len(set(rules.values())) > 1:
                common = q["tick"]
            if q["action"] == "WAIT":
                require(elapsed < 18 and count < 18, "expired wait")
                windows[q["placement"]] = (int(q["tick"]) if start is None else start, count + 1)
            row.update(
                first_all=int(common == q["tick"]),
                c3_first_reachable=bits["eligible"] * row["live_C3"],
                c3_common=bits["eligible"] * row["all_before"],
            )
            seq.append(row)
        require(len(seq) == len({q["tick"] for q in seq}), "repeat")
        if led["started"] == "1":
            for rule in ARMS:
                t, m = div.get(rule, (NA, len(seq)))
                if rule != arm:
                    rec = prefixes[order, rule]
                    require(
                        rec["first_tick"] == t
                        and rec["alternative_outcome"] == NA
                        and int(rec["matched"]) == m,
                        "prefix mismatch",
                    )
                if (order, rule) in tapes:
                    rec = tapes[order, rule]
                    require(
                        rec["first_difference"] == t and rec["alternative_outcome"] == NA,
                        "tape mismatch",
                    )
            require((led["changed"] == "1") == any(r["acted"] for r in seq), "behavior")
        events.extend(arm_events(seq, cmds, opens, placement))
        snapshots.extend(seq)
        d = {
            k: led[k]
            for k in (
                "stage",
                "order",
                "block_id",
                "arm",
                "position",
                "template",
                "phase",
                "shift",
                "relative_rl_phase",
                "delay_ms",
                "started",
                "finished",
                "status",
                "at42",
            )
        }
        cells = dict(
            d,
            name=name,
            choices=len(seq),
            places=len({z["placement"] for z in seq}),
            first_any_fork=common,
            first_eligible=next((x["tick"] for x in seq if x["eligible"]), None),
            actual_first=next((x["tick"] for x in seq if x["acted"]), None),
            first_C3_difference=div.get("C3", (None,))[0],
            observed=int(bool(seq)),
            nonstarted=int(led["started"] != "1"),
        )
        cells.update({k: sum(x[k] for x in seq) for k in FLAGS})
        cells.update(
            {
                k + "_segments": len({x["placement"] for x in seq if x[k]})
                for k in ("risk", "eligible", "c3_actual", "acted")
            }
        )
        cases.append(cells)
    require(
        not measures
        and len(cases) == len({q["name"] for q in cases})
        and len(options) == len(snapshots),
        "incomplete sample",
    )
    return cases, snapshots, events


def public(row):
    cols = (
        "name",
        "stage",
        "block_id",
        "arm",
        "phase",
        "shift",
        "delay_ms",
        "template",
        "placement",
        "epoch",
        "version",
        "tick",
        "source",
        "age_ms",
        "iters",
        "confirmed",
        "sent_before",
        "ready",
        "native",
        "dz_mm",
        "xy",
        "z",
        "progress",
        "bottom",
        "lower",
        "wrist",
        "consecutive",
        "wait_age",
        "wait_count",
        "why",
        *FLAGS,
        *ARMS,
        "all_before",
        "first_all",
        "live_C0",
        "live_C1",
        "live_C2",
        "live_C3",
        "action",
        "state",
        "rx",
        "proposal_cid",
        "bind_ms",
        "choice_sha",
    )
    return {k: row[k] for k in cols}
