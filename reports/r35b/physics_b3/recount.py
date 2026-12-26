"""Read-only recount for the sealed simulation batch. No launch capability."""

import argparse
import csv
import hashlib
import io
import json
import math
import struct
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ORIGIN = 5750
END = 26750
STATE = struct.Struct("<64d")
FEED = struct.Struct("<52dQ")


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(p):
    return json.loads(p.read_bytes())


def sha(p):
    need(p.is_file() and not p.is_symlink(), p.name)
    return hashlib.sha256(p.read_bytes()).hexdigest()


def csv_bytes(rows):
    f = io.StringIO()
    w = csv.DictWriter(
        f, fieldnames=list(dict.fromkeys(k for r in rows for k in r)), lineterminator="\n"
    )
    w.writeheader()
    for row in rows:
        w.writerow(
            {
                k: json.dumps(v, separators=(",", ":")) if isinstance(v, (dict, list)) else v
                for k, v in row.items()
            }
        )
    return f.getvalue().encode()


def encode(x):
    return (json.dumps(x, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()


def verify_files(d, hashes):
    for name, h in hashes.items():
        need(Path(name).name == name and sha(d / name) == h, "digest " + name)


def physical(folder):
    """Compute physical window and simultaneous prior lift independently of labels."""
    raw = (folder / "states.bin").read_bytes()
    n, rem = divmod(len(raw), STATE.size)
    need(not rem and n > ORIGIN, "short state stream")

    def frame(k):
        row = STATE.unpack_from(raw, k * STATE.size)
        need(k == row[0] and all(map(math.isfinite, row)), "state index or value")
        return row

    lifted = floor = None
    path = 0.0
    prev = None
    for k in range(ORIGIN, min(END, n)):
        r = frame(k)
        if r[59] == 3 and r[61] == 0 and r[51] >= 0.580 and lifted is None:
            lifted = k
        if floor is None and int(r[61]) & 2:
            floor = k
        if prev is not None:
            path += math.dist(r[8:10], prev)
        prev = r[8:10]

    def window(end):
        if end is None or end > n or end - 100 < ORIGIN:
            return dict(passed=None)
        tail = [frame(i) for i in range(end - 100, end)]
        xy = max(math.dist(r[49:51], (0.425, 0.9)) for r in tail)
        speed = max(math.hypot(*r[56:59]) for r in tail)
        placed = all(int(r[61]) & 4 and r[59] == 0 for r in tail)
        return dict(
            passed=bool(
                placed
                and lifted is not None
                and lifted < end - 100
                and xy <= 0.015
                and speed < 0.015
            ),
            max_xy_mm=1000 * xy,
            max_speed_mm_s=1000 * speed,
            min_tcp_object_m=min(math.dist(r[15:18], r[49:52]) for r in tail),
            support_and_no_pads=placed,
        )

    at42 = window(END)
    data = read(folder / "result.json")
    tick = data["agent"]["done_tick"] if data["agent"]["claimed_success"] else None
    claim = window(ORIGIN + tick * 5 if tick is not None and 0 <= tick <= 4200 else None)
    score = data["score"]
    need(score["origin_step"] == ORIGIN and score["dual_lift_step"] == lifted, "lift")
    need(abs(path - score["task_path_m"]) < 1e-9, "path")
    return dict(
        frames=n,
        lift_step=lifted,
        floor_step=floor,
        claim_tick=tick,
        claim_window=claim,
        at42=at42,
        path_m=score["task_path_m"],
        clean=score["clean_end"],
        safe=score["safe"],
        safety_stop=score["safety_stop"],
        control_ok=score["control_ok"],
        hold_step=score["hold_step"],
        hold_frames=score["hold_frames"],
        terminal_reason=score["terminal_reason"],
        post_cutoff_actions=score["post_cutoff_actions"],
    )


def project_raw(root):
    hashes = read(root / "matrix_seal.json")
    verify_files(root, hashes)
    plan = read(PLAN)
    runs = read(root / "runs.json")
    report = read(root / "report.json")
    cells = plan["cells"]
    need(
        report["reruns"] == 0
        and report["allocated"] == len(cells)
        and report["attempted"] == len(runs),
        "counts",
    )
    need([r["run_id"] for r in runs] == [c["run_id"] for c in cells[: len(runs)]], "order")
    need(all(a["end_ns"] < b["start_ns"] for a, b in zip(runs, runs[1:], strict=False)), "overlap")
    req = read(root / "request.json")
    need(req["config"] == read(CONFIG) and req["review"] == read(REVIEW), "configuration")
    projected = []
    for i, c in enumerate(cells):
        name = c["run_id"]
        folder = root / name
        row = dict(cell=c, attempted=i < len(runs), checked=i < report["checked"])
        projected.append(row)
        if not row["attempted"]:
            continue
        run = runs[i]
        need(read(root / f"intent-{i:02}.json") == c, "assignment")
        row.update(
            cold_start=run["cold_start"],
            elapsed_s=(run["end_ns"] - run["start_ns"]) / 1e9,
            returncode=run.get("returncode"),
        )
        if not run.get("seal"):
            continue
        need(sha(folder / "hashes.json") == run["seal"], "nested seal")
        seal = read(folder / "hashes.json")
        verify_files(folder, seal)
        row.update(seal=run["seal"], sources=seal)
        if not {"result.json", "states.bin"} <= seal.keys():
            continue
        row["physical"] = physical(folder)
        data = read(folder / "result.json")
        need(data["run_id"] == name, "foreign result")
        row["online"] = data.get("online")
        row["task"] = data.get("task")
        if row["checked"]:
            checked = read(root / f"checked-{i:02}.json")
            need(checked["run_id"] == name, "foreign judgment")
            row.update(project(folder, checked, data))
    return dict(
        matrix_seal=sha(root / "matrix_seal.json"),
        source_hashes=hashes,
        allocated=len(cells),
        attempted=len(runs),
        cold_starts=report["cold_starts"],
        unknown_starts=report["unknown_starts"],
        checked=report["checked"],
        missing=report["missing"],
        reruns=report["reruns"],
        first_fault=report["first_fault"],
        rows=projected,
        registered=registered(report.get("analysis", {})),
    )


PLAN = ROOT / "research/r35b/b3/preregistration.json"
CONFIG = ROOT / "research/r35b/async31/config.json"
REVIEW = ROOT / "reports/r35b/async31/review.json"
FLAGS = ["physical_window_42", "credible_on_time_claim", "full_acceptance"]
BUSY = "terminal_busy_count"
SIGNALS = ["age", "latest_busy", "id_changed"]
COSTS = [
    "withdrawals",
    "redecisions",
    "effective_replacements",
    "arm_proposals",
    "drive",
    "inferred",
    "skipped_frames",
    "decision_skips",
    "base_path_m",
]


def registered(a):
    return {k: a.get(k) for k in ("endpoints_met", "mechanism_supported", "r1_40")}


def project(folder, r, data):
    need(
        r["execution_sha"] == read(REVIEW)["execution_sha"] and r["config_sha256"] == sha(CONFIG),
        "run version",
    )
    frames = {
        (int(f[0]), f[-1]): (int(f[6]), int(f[7]))
        for f in FEED.iter_unpack((folder / "feed.bin").read_bytes())
    }
    need(len(frames) == r["feed_count"], "frame count")
    events = []
    for c in r["commands"]:
        v = c["vote"]
        app = c["application"] or {}
        sent = c["send"] or {}
        active, busy = frames[c["proposal_tick"], c["proposal_arrival_ns"]]
        latest, lb = frames[v["latest_tick"], v["arrival_ns"]]
        need((latest, lb) == (v["active_cmd"], v["arm_busy"]), "gate frame")
        wall = sent["send_ns"] - c["proposal_arrival_ns"] if sent else None
        need((wall / 1e6 if sent else None) == c["clocks_ms"]["proposal_wall_ms"], "proposal age")
        ev = dict(
            run_id=r["run_id"],
            sim_step=app.get("step"),
            tick=c["proposal_tick"],
            event=app.get("event") or v["state"],
            request_id=c["cid"],
            epoch=c["epoch"],
            phase=c["phase"],
            reason=v["reason"],
            evidence_id=r["seal_sha256"],
            op=c["op"],
            proposal_active=active,
            proposal_busy=busy,
            latest_tick=v["latest_tick"],
            latest_active=latest,
            latest_busy=lb,
            prior_id=v["prior_id"],
            prior_seen=v["prior_seen"],
            seen_tick=v["seen_tick"],
            owner=hashlib.sha256(v["owner"].encode()).hexdigest()[:16],
            r0=v["r0"],
            r1=v["r1"],
            proposal_wall_ns=wall,
            latest_wall_ms=c["clocks_ms"]["latest_wall_ms"],
            gate_age_ms=v["latest_wall_age_ms"],
            inject_ms=c["clocks_ms"]["injection_ms"],
            arrival_ns=c["proposal_arrival_ns"],
            observed_ns=c["observation_ns"],
            latest_visible_ns=v["visible_ns"],
            gate_ns=v["gate_ns"],
            send_ns=sent.get("send_ns"),
            rx_ns=app.get("mono_ns"),
            rx_tick=app.get("tick"),
            apply_step=app.get("apply_step"),
            state=v["state"],
            disposition=c["disposition"],
            level=c["level"],
            accepted=app.get("accepted"),
            late=c["late"],
            unresolved=c["unresolved"],
            rollback=bool(c["rollback"]),
            next_tick=c["next_decision_tick"],
            next_id=c["next_id"],
            redecision=c["redecision"],
            replacement=c["effective_replacement"],
        )
        events.append(ev)
    drop = {"commands", "identities", "safety_events"}
    return dict(metrics={k: v for k, v in r.items() if k not in drop}, events=events)


def valid(r):
    m = r.get("metrics", {})
    return bool(
        r["checked"]
        and m["validated"]
        and not m["pending"]
        and not m["unresolved"]
        and not m["red_lines"]
    )


def check_command(e, following):
    withdrawn = e["state"] == "withdrawn"
    if withdrawn:
        need(
            e["send_ns"] is None
            and e["rx_tick"] is None
            and e["apply_step"] is None
            and e["disposition"] == "withdrawn",
            "veto effect",
        )
    if e["event"] == "busy":
        need(e["disposition"] == "rejected" and e["accepted"] is False, "unbound busy")
    if e["replacement"]:
        n = following
        need(
            withdrawn
            and e["reason"] in ("arm_busy", "selection_unobserved")
            and e["rollback"]
            and e["redecision"]
            and n
            and e["next_id"] == n["request_id"] > e["request_id"]
            and n["op"] == 1
            and n["state"] == "sent"
            and all(n[k] == e[k] for k in ("epoch", "phase", "owner"))
            and n["level"] == "drive"
            and not n["late"]
            and n["apply_step"] < END
            and n["accepted"] is True
            and n["disposition"] == "received",
            "invalid replacement",
        )


def control_rows(rows):
    for r in rows:
        c = r["cell"]
        if c["delay_ms"] != 40 or c["scheduler"] != "R0":
            continue
        for e in r.get("events", []):
            if e["op"] != 1 or e["send_ns"] is None:
                continue
            truth = None
            if e["event"] == "busy" and e["disposition"] == "rejected":
                truth = True
            if e["event"] == "submit" and e["disposition"] == "received":
                truth = False
            yield dict(
                run_id=c["run_id"],
                transport=c["transport"],
                repeat=c["repeat"],
                cid=e["request_id"],
                proposal=e["tick"],
                latest=e["latest_tick"],
                rx=e["rx_tick"],
                proposal_wall_ms=e["proposal_wall_ns"] / 1e6,
                proposal_active=e["proposal_active"],
                latest_active=e["latest_active"],
                truth_busy=truth,
                age=e["proposal_wall_ns"] >= 53510196,
                latest_busy=bool(e["latest_busy"]),
                id_changed=e["proposal_active"] != e["latest_active"],
            )


def controls(rows):
    cmds = list(control_rows(rows))
    selections = []
    for route in ("direct", "xr", "all"):
        for trial in [1, 2, 3, None] if route != "all" else [None]:
            sub = [
                r for r in cmds if route in ("all", r["transport"]) and trial in (None, r["repeat"])
            ]
            diff = next((r for r in sub if len({r[k] for k in SIGNALS}) > 1), None)
            for name in SIGNALS:
                known = [r for r in sub if r["truth_busy"] is not None]
                tp = sum(r[name] and r["truth_busy"] for r in known)
                fp = sum(r[name] and not r["truth_busy"] for r in known)
                pos = sum(r["truth_busy"] for r in known)
                selections.append(
                    dict(
                        transport=route,
                        repeat=trial,
                        rule=name,
                        actual_sends=len(sub),
                        unknown=len(sub) - len(known),
                        hit=tp,
                        miss=pos - tp,
                        false_positive=fp,
                        true_negative=len(known) - pos - fp,
                        sensitivity=tp / pos if pos else None,
                        first_disagreement=(
                            diff["run_id"] + "#" + str(diff["cid"]) if diff else None
                        ),
                    )
                )
    return cmds, selections


def compare(rows):
    pairs = []
    for i in range(0, len(rows), 2):
        a, b = rows[i : i + 2]
        c = a["cell"]
        need(c["pair_id"] == b["cell"]["pair_id"], "adjacency")
        x, y = (a, b) if c["scheduler"] == "R0" else (b, a)
        p, q = x.get("metrics", {}), y.get("metrics", {})
        good = valid(x) and valid(y)
        pair = dict(
            pair_id=c["pair_id"],
            transport=c["transport"],
            delay_ms=c["delay_ms"],
            repeat=c["repeat"],
            first=c["scheduler"],
            R0_valid=valid(x),
            R1_valid=valid(y),
            triggered=None if not valid(x) else p[BUSY] > 0,
            witness=bool(good and p[BUSY] and q["effective_replacements"] and q["full_acceptance"]),
        )
        for k in [*FLAGS, BUSY, *COSTS]:
            v, w = p.get(k), q.get(k)
            d = w - v if good and None not in (v, w) else None
            pair[k + "_R0"] = v
            pair[k + "_R1"] = w
            pair[k + "_delta"] = d
            if k in [*FLAGS, BUSY]:
                pair[k + "_outcome"] = (
                    "unknown"
                    if d is None
                    else "tie"
                    if d == 0
                    else "win"
                    if (d > 0) != (k == BUSY)
                    else "loss"
                )
        pairs.append(pair)
    strata = []
    for route in ("direct", "xr"):
        for delay in (0, 40):
            sub = [p for p in pairs if (p["transport"], p["delay_ms"]) == (route, delay)]
            need(len(sub) == 3, "stratum")
            for k in [*FLAGS, BUSY]:
                outcomes = [p[k + "_outcome"] for p in sub]
                counts = {t: outcomes.count(t) for t in ("win", "tie", "loss", "unknown")}
                d, u = counts["win"] - counts["loss"], counts["unknown"]
                strata.append(
                    dict(
                        transport=route,
                        delay_ms=delay,
                        endpoint=k,
                        **counts,
                        evaluable=3 - u,
                        lower=(d - u) / 3 if k in FLAGS else None,
                        upper=(d + u) / 3 if k in FLAGS else None,
                        R0_triggered=sum(p["triggered"] is True for p in sub),
                        witnesses=sum(p["witness"] for p in sub),
                    )
                )
    return pairs, strata


def analyze(d):
    rows = d["rows"]
    pairs, strata = compare(rows)
    witnesses = []
    for p in pairs:
        if not p["witness"]:
            continue
        block = [r for r in rows if r["cell"]["pair_id"] == p["pair_id"]]
        x, y = sorted(block, key=lambda r: r["cell"]["scheduler"])
        busy = next(e for e in x["events"] if e["event"] == "busy")
        veto = next(e for e in y["events"] if e["replacement"])
        action = next(e for e in y["events"] if e["request_id"] == veto["next_id"])
        witnesses.append(dict(pair=p["pair_id"], R0_busy=busy, R1_unsent=veto, R1_drive=action))
    episodes = []
    events = []
    costs = []
    for r in rows:
        c = r["cell"]
        m = r.get("metrics", {})
        f = r.get("physical", {})
        cmd = r.get("events", [])
        for i, e in enumerate(cmd):
            check_command(e, cmd[i + 1] if i + 1 < len(cmd) else None)
        if m:
            need(m[BUSY] == sum(e["event"] == "busy" for e in cmd), "busy recount")
            need(m["effective_replacements"] == sum(e["replacement"] for e in cmd), "replace count")
            need(m["withdrawals"] == sum(e["state"] == "withdrawn" for e in cmd), "withdrawals")
            need(m["arm_proposals"] == sum(e["op"] == 1 for e in cmd), "ARM denominator")
            if not m["safety_stop"]:
                need(f["at42"]["passed"] == m[FLAGS[0]], "physical recount")
            if m[FLAGS[1]]:
                need(
                    f["claim_window"]["passed"] and m["claim_tick"] == f["claim_tick"] <= 4200,
                    "claim window",
                )
            if m[FLAGS[2]]:
                need(
                    valid(r)
                    and not m[BUSY]
                    and all(m[k] for k in FLAGS)
                    and r["task"]["status"] == "verified",
                    "false acceptance",
                )
            for clock, stats in m["delay_distributions_by_clock"].items():
                costs.append(dict(run_id=c["run_id"], clock=clock, **stats))
        events += cmd
        episodes.append(
            dict(
                **c,
                case_key="F1",
                route=c["transport"],
                condition="async",
                policy="H1/G1",
                seed=0,
                origin_step=ORIGIN,
                checked=r["checked"],
                attempted=r["attempted"],
                valid_pair_side=valid(r),
                terminal_reason=m.get("reason"),
                safety_stop=m.get("safety_stop"),
                at42=m.get(FLAGS[0]),
                claim_tick=m.get("claim_tick"),
                verified_claim42=m.get(FLAGS[1]),
                task_path_m=m.get("base_path_m"),
                evidence_sha256=r.get("seal"),
                **{
                    k: m.get(k)
                    for k in [
                        *FLAGS,
                        BUSY,
                        *COSTS,
                        "busy_per_ARM_proposal",
                        "unresolved",
                        "pending",
                        "duplicates",
                        "timeouts",
                        "red_lines",
                        "late_actions",
                        "status",
                        "validated",
                        "decision_count",
                    ]
                },
                **{
                    k: sum(e["reason"] == k and e["state"] == "withdrawn" for e in cmd)
                    if m
                    else None
                    for k in ("arm_busy", "selection_unobserved")
                },
                hold_step=f.get("hold_step"),
                lift_step=f.get("lift_step"),
                max_xy_mm=f.get("at42", {}).get("max_xy_mm"),
                max_speed_mm_s=f.get("at42", {}).get("max_speed_mm_s"),
                min_tcp_object_m=f.get("at42", {}).get("min_tcp_object_m"),
                elapsed_s=r.get("elapsed_s"),
            )
        )
    cmds, rules = controls(rows)
    return {
        "episodes.csv": csv_bytes(episodes),
        "events.jsonl": b"".join(
            (json.dumps(e, separators=(",", ":")) + "\n").encode() for e in events
        ),
        "timing.csv": csv_bytes(costs),
        "witnesses.json": encode(witnesses),
        "pairs.csv": csv_bytes(pairs),
        "comparisons.csv": csv_bytes(strata),
        "R0_arm.csv": csv_bytes(cmds),
        "controls.csv": csv_bytes(rules),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, help="optional sealed raw output on original host")
    parser.add_argument("--export", type=Path, help="new directory only, requires --raw")
    args = parser.parse_args()
    if args.raw:
        d = project_raw(args.raw)
    else:
        need(not args.export, "need raw")
        d = read(HERE / "projection.json")
        runs = {r["cell"]["run_id"]: r for r in d["rows"] if r["checked"]}
        for r in runs.values():
            r["events"] = []
        for line in (HERE / "events.jsonl").read_bytes().splitlines():
            e = json.loads(line)
            runs[e["run_id"]]["events"].append(e)
    need(read(PLAN)["cells"] == [r["cell"] for r in d["rows"]], "changed allocation")
    outputs = analyze(d)
    for r in d["rows"]:
        r.pop("events", None)
    outputs["projection.json"] = encode(d)
    if args.export:
        args.export.mkdir(mode=0o700)
        for k, v in outputs.items():
            with (args.export / k).open("xb") as f:
                f.write(v)
    else:
        manifest = read(HERE / "manifest.json")
        verify_files(HERE, manifest["published_sha256"])
        need(
            sha(PLAN) == manifest["matrix_sha256"]
            and sha(CONFIG) == manifest["config_sha256"]
            and sha(REVIEW) == manifest["review_file_sha256"],
            "version",
        )
        for k, v in outputs.items():
            need((HERE / k).read_bytes() == v, "mismatch " + k)
    print(
        json.dumps(
            {k: v for k, v in d.items() if k not in ("source_hashes", "rows")},
            ensure_ascii=False,
            indent=2,
        )
    )
    print("Mode:", "sealed raw sources" if args.raw else "published projection only")


if __name__ == "__main__":
    main()
