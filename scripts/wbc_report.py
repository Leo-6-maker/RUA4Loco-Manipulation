"""Immutable trial census, paired evidence and reproducibility checks for c02."""

import csv
import math
import subprocess
import sys
from statistics import median

import numpy as np
from review_sys0 import hand
from wbc_ledger import HISTORY, KEY, ROOT, check, lines, log, need, read, schedule, sha, write_json

from rua.evaluation.paired import fraction, paired, rates
from rua.evaluation.r1 import restarts
from rua.evaluation.r3 import qualified
from rua.evaluation.record import run_dir
from rua.harness.evidence import confirmed_stop


def save(path, rows):
    rows = list(rows)
    with path.open("x", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=list(dict.fromkeys(k for row in rows for k in row)), lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(rows)


def replay_truth(folder, api, out):
    dest = out / (api.parent.name + "-" + api.name + ".json")
    subprocess.run(
        [sys.executable, "scripts/wbc_truth.py", folder, api / "receipts.json", dest], check=True
    )
    need(read(dest) == read(api / "truth.json"), "independent repeat " + folder.name)
    return read(dest)


def check_hand(folder):
    """Temporal check evaluated at each actual provider completion, independent of finger scorer."""
    h = hand(folder)
    req = []
    data = []
    for wall, tag, v in lines(folder / "ros.jsonl"):
        if tag == "hand_sent":
            req.append(v)
        if tag != "hand_effect":
            continue
        send = req[-1]
        q = send["seq"]
        current = h[(h[:, 0] >= send["issued"]) & (h[:, 0] <= v[0])]
        matching = current[current[:, 4] == q]
        gap = matching[:, 8] + matching[:, 9] + 0.001048
        okay = (
            (np.abs(gap - send["gap"]) <= 0.002)
            & (np.abs(matching[:, 8] - matching[:, 9]) < 0.001)
            & (matching[:, 10] == 15)
            & (matching[:, 11] == 0)
            & (np.abs(matching[:, 6] - send["travel"]) <= 1e-9)
        )
        since = max(np.where(~okay)[0], default=-1) + 1
        settled = matching[since:]
        sim = settled[-1, 1] - settled[0, 1] if len(settled) else 0.0
        proof = bool(
            sim >= 0.15 - 1e-9
            and len(matching) > 1
            and np.max(np.diff(matching[:, 0])) <= 0.1
            and 0 <= wall - v[0] <= 0.1
            and 0 <= matching[0, 0] - send["issued"] <= 0.1
            and wall - send["issued"] <= 2.2
            and np.max(abs(current[:, 67:69])) < 0.1
            and np.max(abs(current[:, 107:109])) <= 8
            and np.all(np.ptp(matching[:, 8:10], axis=0) > 0.030)
            and np.count_nonzero(matching[:, 3] == 1) == 1
        )
        # Separate physical witness: actual site separation and paired proprioception,
        # not the provider's hand_effect bit.
        active = matching[(matching[:, 1] >= v[1] - 0.15 - 1e-9)]
        tail = matching[::-1]
        bad = np.where(abs(tail[:, 7] - send["gap"]) > 0.002)[0]
        valid = tail[: bad[0]] if len(bad) else tail
        truth = bool(
            len(valid) > 0
            and len(active) > 1
            and valid[0, 1] - valid[-1, 1] >= 0.15 - 1e-9
            and max(abs(active[:, 7] - send["gap"])) <= 0.002
            and np.all(active[:, 10] == 15)
            and not active[:, 11].any()
        )
        possible = next((s[0] for s in settled if s[1] - settled[0, 1] >= 0.15 - 1e-9), None)
        data.append(
            dict(
                run=folder.name,
                id=q,
                provider="PASS",
                H2="PASS" if proof else "FAIL",
                truth="PASS" if truth else "FAIL",
                request=send["issued"],
                receipt=matching[0, 0],
                reported=wall,
                possible=possible,
                delay_ms=1000 * (wall - possible) if possible else None,
                settle_s=sim,
                actual_mm=v[7] * 1000,
                request_mm=send["gap"] * 1000,
                peak_N=float(abs(current[:, 107:109]).max()),
                peak_speed=float(abs(current[:, 67:69]).max()),
            )
        )
    return data


def audit(folder):
    for k, h in read(folder / "hashes.json").items():
        need(sha(folder / k) == h, k)
    if read(folder / "metrics.json")["status"] != "PASS":
        need(read(folder / "metrics.json")["status"] == "FAIL", "preserve original fail")
        check = None
    else:
        check = qualified(folder, "fixed")
    z = read(folder / "metrics.json")
    b = z["v1"]["B_hold"]
    c = z["chain"]
    h = z["hold"]
    stop = confirmed_stop(c["ack"], "HOLD", c["late_apply"], h["last_s"]["arm_rad"])
    ev = lines(folder / "ros.jsonl")
    need(not any(k == "send" for _, k, _ in ev), "publication")
    sim = np.fromfile(folder / "sim.bin", dtype="<f8").reshape(-1, 32)
    data = hand(folder)
    ph = {v: t for t, k, v in ev if k == "phase"}
    slab = (sim[:, 0] >= ph["B_hold"]) & (sim[:, 0] < ph["R1_drift"])
    active = sim[slab]
    feet = data[slab, 10]
    drift = h["from_ack"]["peak_mm"]
    need(
        c["last_apply"] < c["change"] < c["ack"] and stop and (check is None or check["drop"] == 0),
        "stop",
    )
    need(
        len(data) == len(sim) and np.all(data[:, 1] == sim[:, 1]) and np.all(feet == 15), "support"
    )
    return dict(
        native=z["status"],
        control_hz=b["control_hz"],
        physics_hz=b["physics_hz"],
        policy_hz=b["policy_hz"],
        leg_hz=b["rl_hz"],
        rtf=b["rtf"],
        cpu=b["cpu_cores"],
        rss_mib=b["peak_rss_mib"],
        hold_wall=b["wall_s"],
        sim_s=b["sim_s"],
        z_span_mm=b["z_span_mm"],
        tcp_drift_mm=b["tcp_drift_mm"],
        max_gap_wall_ms=1000 * max(np.diff(active[:, 0])),
        max_gap_sim_ms=1000 * max(np.diff(active[:, 1])),
        feedback_max_ms=b["max_age_ms"],
        ctrl_samples=len(active),
        foot_samples=int(sum(feet == 15)),
        leg_inferences=b["counts"][0],
        arm_apply=b["counts"][2],
        base_apply=b["counts"][3],
        stale=b["counts"][4],
        request_wall=c["publish"],
        ack_wall=c["ack"],
        last_apply_wall=c["last_apply"],
        hold_callbacks=c["callbacks"],
        stop=stop,
        after_ack_mm=drift,
        tail_rad=h["last_s"]["arm_rad"],
        interventions=len(z["v1"]["interventions"]),
        motion_publications=sum(k == "send" for _, k, _ in ev),
        elapsed=read(folder / "exit.json")["mono"] - read(folder / "manifest.json")["mono"],
        raw_sha=sha(folder / "hashes.json"),
    )


def verdict(api, truth):
    obs = read(api / "observation.json")
    r = obs["result"]
    status = {"VERIFIED": "PASS", "FAILED": "FAIL"}.get(r["effect"], "UNKNOWN")
    t = truth.get("initial", {})
    reject = r["dispatch"] == "NONE"
    return dict(
        provider=r["provider_status"],
        effect=r["effect"],
        H2=status,
        truth=truth["status"],
        dispatched=int(not reject),
        rejected=int(reject),
        dispatch=r["dispatch"],
        correct_stale_reject=bool(
            reject and r["reason"] == "STALE_OBSERVATION" and t.get("valid") and not t.get("fresh")
        ),
        success=int(truth["status"] == "PASS"),
        agent=obs["agent"],
        lookup_ms=1000 * obs["duration"],
        rereads=r["rereads"],
        reason=r["reason"],
        start=obs["started"],
        source_seq=t.get("seq"),
        initial_ms=t.get("age", 0) * 1000,
        last_seq=truth.get("final", {}).get("seq"),
        delivered_ms=(truth["final"]["age"] * 1000 if "final" in truth else None),
        decided=r["decided"],
        verify_ms=1000 * (r["decided"] - truth["first_possible"]),
        remaining_s=r["remaining_budget"],
    )


def grouped(rows):
    def compare(name):
        return rates([(r.get(name, "UNKNOWN"), r.get("truth", "UNKNOWN")) for r in rows])

    return dict(
        n=len(rows),
        provider=compare("provider"),
        harness=compare("H2"),
        only_harness_pass=sum(r.get("provider") == "FAIL" and r.get("H2") == "PASS" for r in rows),
        only_provider_pass=sum(r.get("provider") == "PASS" and r.get("H2") == "FAIL" for r in rows),
        both_known=sum(
            r.get("provider") in ("PASS", "FAIL") and r.get("H2") in ("PASS", "FAIL") for r in rows
        ),
        prices_ms=[float(r["verify_ms"]) for r in rows if r.get("verify_ms") is not None],
    )


def counts(rows, total):
    def calc(k):
        return sum(r.get(k, 0) for r in rows)

    started = len(rows)
    return dict(
        registered=total,
        started=started,
        unstarted=total - started,
        native_pass=sum(r.get("native") == "PASS" for r in rows),
        dispatched=calc("dispatched"),
        refused=calc("rejected"),
        correct_stale_reject=calc("correct_stale_reject"),
        qualified_success=sum(r.get("status") == "PASS" and r.get("success") == 1 for r in rows),
        scorable=sum(r.get("truth") in ("PASS", "FAIL") for r in rows),
        success=calc("success"),
        failure=sum(r.get("truth") == "FAIL" for r in rows),
        unknown=sum(r.get("truth") not in ("PASS", "FAIL") for r in rows),
        technical=sum(r.get("status") == "TECH_ERROR" for r in rows),
        stops=sum(r.get("status") == "SAFETY_STOP" for r in rows),
        rereads=calc("rereads"),
        per_started=fraction(calc("success"), started),
        median_ms=median(r["lookup_ms"] for r in rows if "lookup_ms" in r)
        if any("lookup_ms" in r for r in rows)
        else None,
    )


def evidence(row):
    original = ROOT / "slots" / row["slot"]
    if (original / "api/truth.json").is_file():
        return original
    matches = [
        path
        for path in (ROOT / "postmortem").glob("*/postmortem.json")
        if read(path)["run"] == row["run"] and read(path)["slot"] == row["slot"]
    ]
    need(len(matches) == 1, "ambiguous or missing review for " + row["slot"])
    return matches[0].parent


def compare_r(rows):
    freeze = read(ROOT / "confirm.json")
    items = []
    for pair in range(1, 7):
        part = [r for r in rows if r.get("pair") == pair]
        if len(part) != 2 or not all(r.get("native") for r in part):
            items.append(dict(pair=pair, eligible=False, status="INCOMPLETE", total=len(part)))
            continue
        a, b = sorted(part, key=lambda r: r["arm"])
        path = [ROOT / "runs" / r["run"] for r in (a, b)]
        settings = []
        for r, p in zip((a, b), path, strict=True):
            m = read(p / "manifest.json")
            settings.append(
                dict(
                    task=freeze["task"],
                    verification=freeze["verification"],
                    deadline=r["deadline"],
                    pair=r["pair"],
                    condition=r["condition"],
                    provider=m["harness"]["provider"],
                    seed=m["seed"],
                    startup=read(p / "metrics.json")["startup"],
                    scene=m["sys0"]["model"],
                )
            )
        gate = restarts([read(p / "metrics.json") for p in path])[0]
        ok = (
            paired(*settings)
            and gate["status"] == "PASS"
            and all(r.get("truth") in ("PASS", "FAIL") for r in part)
        )
        normal = a["condition"] == "nominal"
        old_refs = [read(evidence(r) / "api/truth.json")["initial"] for r in (a, b)]
        matched = all(ref["valid"] and ref["fresh"] == normal for ref in old_refs)
        items.append(
            dict(
                pair=pair,
                order="".join(r["arm"] for r in part),
                condition=a["condition"],
                A=a["run"],
                B=b["run"],
                eligible=ok and matched and all(r["native"] == "PASS" for r in part),
                qualified_delta=int(b["success"] and b["native"] == "PASS")
                - int(a["success"] and a["native"] == "PASS"),
                old_refs_valid=matched,
                F=gate["status"],
                tcp_mm=gate["xyz_mm"]["tcp"],
                imu_mm=gate["xyz_mm"]["imu"],
                body_mm=gate["xyz_mm"]["base"],
                arm_rad=float(gate["arm_rad"]),
                a_success=a["success"],
                b_success=b["success"],
                delta=b["success"] - a["success"],
                a_refused=a["rejected"],
                b_refused=b["rejected"],
                a_ms=a["lookup_ms"],
                b_ms=b["lookup_ms"],
                extra_ms=b["lookup_ms"] - a["lookup_ms"],
            )
        )
    return items


def report(action):
    check()
    out = run_dir(ROOT, action)
    witness = out / "audit"
    witness.mkdir()
    slots = []
    hands = []
    preflight = []
    phases = log()
    actual = {e["slot"]: e for e in phases if e["kind"] == "finish"}
    for role in schedule():
        item = role["slot"]
        if item not in actual:
            slots.append(dict(**role, status="NOT_RUN", reason="R0 sealed"))
            continue
        event = actual[item]
        row = dict(
            **role,
            status=event["status"],
            commit=event["git_commit"],
            run=event["run"],
            ledger_reason=event["reason"],
        )
        sd = evidence(row) if event["run"] else ROOT / "slots" / item
        if (sd / "postmortem.json").exists():
            review = read(sd / "postmortem.json")
            row["review"] = (
                f"original {review['original']}, SIGINT {review['sigint_line']}, WBC log errors {review['error_lines']}"
            )
        if event["run"] and (sd / "api/truth.json").exists():
            folder = ROOT / "runs" / event["run"]
            facts = audit(folder)
            row.update(facts)
            truth = replay_truth(folder, sd / "api", witness)
            row.update(verdict(sd / "api", truth))
            row["qualified_success"] = int(row["status"] == "PASS" and row["success"] == 1)
            if (sd / "api/path.json").exists():
                path = read(sd / "api/path.json")
                r = read(sd / "api/refusal.json")
                preflight.append(
                    dict(
                        slot=item,
                        run=event["run"],
                        time=path["epoch"],
                        source_time=path["controller_origin"],
                        request=path["request"]["ee"]["waypoints"][0]["position"],
                        M=path["M"],
                        R=path["R"],
                        D=path["D"],
                        second=path["effective"][0][1][1],
                        theta_deg=math.degrees(path["rotation_rad"]),
                        initial_mm=1000 * path["offsets_m"][0],
                        effective_first_mm=1000 * path["offsets_m"][1],
                        second_mm=1000 * path["offsets_m"][2],
                        peak_mm=1000 * path["offsets_m"][3],
                        reason=r["result"]["reason"],
                        agent=r["agent"],
                        publishes=facts["motion_publications"],
                    )
                )
            hands.extend(dict(slot=item, **h) for h in check_hand(folder))
        slots.append(row)
    for stage, context, cap, reason in [
        ("W0", "table", 4, "G0"),
        ("W0", "loaded", 4, "G0"),
        ("W1", "empty", 2, "envelope"),
        ("W1", "table", 2, "G0"),
        ("W1", "loaded", 2, "G0"),
        ("D0", "table", 3, "G0 W1"),
        ("K0", "loaded", 1, "D0"),
    ]:
        for i in range(1, cap + 1):
            slots.append(
                dict(
                    phase=stage,
                    task=context,
                    slot=f"{stage}-{context}-{i}",
                    status="BLOCKED",
                    reason=reason,
                )
            )
    need(len(slots) == 44, "all slots")
    old = []
    prefix = ROOT / next(e["folder"] for e in phases if e.get("stage") == "H0")
    for p in HISTORY:
        for d in sorted(prefix.glob(p.name + "_*")):
            old.append(dict(case=d.name, **verdict(d, replay_truth(p, d, witness))))
        hands.extend(dict(slot="history", **h) for h in check_hand(p))
    groups = {k: [v for v in slots if v["phase"] == k and v.get("run")] for k in ("W0", "F0", "R0")}
    rows = groups["R0"]
    pairs = compare_r(rows)
    groups.update(
        {
            condition + "_" + arm: [
                v for v in rows if v["condition"] == condition and v["arm"] == arm
            ]
            for condition in ("nominal", "stale")
            for arm in "AB"
        }
    )
    census = {k: counts(v, {"W0": 4, "F0": 10, "R0": 12}.get(k, 3)) for k, v in groups.items()}
    analysis = dict(
        **KEY,
        summary=census,
        paired=pairs,
        history_development=grouped(old),
        W0_development=grouped(groups["W0"]),
        hands_development=grouped(hands),
        F0_held_out=grouped(groups["F0"]),
        R0_information=grouped(rows),
        backend_success_estimated=False,
    )
    for name, values in (
        ("trials", slots),
        ("hands", hands),
        ("history", old),
        ("preflight", preflight),
        ("pairs", pairs),
    ):
        save(out / (name + ".csv"), values)
    write_json(out / "analysis.json", analysis)
    write_json(out / "stages.json", [e for e in phases if e["kind"] == "gate"])
    from wbc_plots import fingers, panel, paths
    from wbc_timeline import history_examples
    from wbc_witness import full

    write_json(out / "timelines.json", history_examples())
    write_json(out / "station2.json", full())
    paths(out)
    fingers(out)
    panel(out, slots)
    print(out, census, flush=True)
    return out
