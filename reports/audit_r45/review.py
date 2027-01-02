"""Recount public R42B-R45 projections. No controller, clock or host archive access."""

import csv
import hashlib
import json
import sys
from collections import defaultdict
from datetime import datetime
from math import comb
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PIN = "cf4ca675ecf7035bc3299b9c124c92d208061a54"
INDEX = "8babf2c83c91b56f3150c8f06a2804782e0f094ccae509743564cdc1d25392a5"
AUDIT = "85647fe3c8f4644ca6dcda63bf2c55ba7369b4893cdabdbd30bc4245db742e6d"
HISTORY = {
    "r42b/C": "d4bd87224d6e87969db624754cbfaa8641c72187352dc4a55c2a76ebb4551d36",
    "r43/C": "d76f816b3e84afb20d3ad2c9b4ede717fdc999d76bbbec71e17c031e974597f1",
    "r43/M": "0fc0ff56d3b25d8ae0334057e7d4d0aed3401dfede1101fad59b7ac4b9cf8e20",
    "r44/G2": "88227bc952be2d4c12c6afcefb5d412c1270a50698f489e60d95a135c5997515",
}
DS, CAP = "V_DS", "V_Cap2"


def check(ok, location):
    if not ok:
        raise ValueError(location)


def read(path, sha):
    data = path.read_bytes()
    check(hashlib.sha256(data).hexdigest() == sha, path)
    return data.decode("utf-8")


def table(path, sha):
    return list(csv.DictReader(read(path, sha).splitlines()))


def validate(root, history):
    # Use the frozen disturbance literal reader on the review branch, not the R45 runtime.
    sys.path.insert(0, str(ROOT))
    from research.r36b.allocation import _templates

    scripts = {
        k: hashlib.sha256(("\n".join(v) + "\n").encode()).hexdigest()
        for k, v in _templates().items()
    }
    base = root / "reports/r45"
    index = json.loads(read(base / "archive_index.json", INDEX))
    audit = json.loads(read(base / "causal_and_mechanism_audit.json", AUDIT))
    chain = index["version_chain"]
    rec = json.loads(read(base / "LAUNCH_RECEIPT.json", chain["receipt_sha256"]))
    start = datetime.fromisoformat(rec["not_before_utc"])
    src = {r["run_id"]: r for r in history}
    unique, tickets, physical = set(), set(), set()
    data, clock = {}, {}
    elapsed = 0.0
    for stage, filename in zip("MTD", ("blocks_m", "blocks_t", "states_d"), strict=True):
        blocks = table(root / f"research/r45/{filename}.csv", rec["blocks_sha256"][stage])
        meta = index["stages"][stage]
        rows = table(base / f"ledgers/{stage}.csv", meta["ledger_sha256"])
        data[stage] = rows
        count = len(rows)
        check(count == rec["stage_caps"][stage] == meta["ticket_files_count"], stage)
        expected = [(b, i, b[f"arm_{i}"]) for b in blocks for i in range(1, int(b["n_arms"]) + 1)]
        for order, ((b, pos, arm), row, arch) in enumerate(
            zip(expected, rows, meta["runs"], strict=True), 1
        ):
            tmpl = b["template"]
            params = {k: int(b[k]) for k in ("phase", "shift", "relative_rl_phase", "vision_seed")}
            origin = (2300 + params["shift"]) * 5 // 2
            check(
                origin % 5 == 0
                and (params["phase"] - 2300 - params["shift"]) % 4 == params["relative_rl_phase"],
                b,
            )
            key = dict(
                campaign=rec["campaign"],
                stage=stage,
                block_id=b["block_id"],
                position=pos,
                arm=arm,
                template=tmpl,
                delay_ms=int(b["xr_added_ms"]),
                origin_step=origin,
                script_sha256=scripts[tmpl],
                **params,
            )
            uid = hashlib.sha256(
                json.dumps(key, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()[:24]
            check(uid not in unique, uid)
            unique.add(uid)
            tickets.add(arch["ticket_sha256"])
            physical.add(arch["physical_json_sha256"])
            for k, v in dict(key, order=order, run_id=uid).items():
                if k in row:
                    check(row[k] == str(v), (uid, k))
            for k in ("order", "run_id", "block_id", "arm", "delay_ms", "at42", "final_phase"):
                check(row[k] == str(arch[k]), (uid, k))
            for k, v in (
                ("exec_git_sha", "execution_sha"),
                ("head_sha", "receipt_commit_sha"),
                ("receipt_sha256", "receipt_sha256"),
            ):
                check(row[k] == chain[v], uid)
            check(row["at42"] in {"0", "1"}, uid)
            if stage == "D":
                old = src[b["source_run_id"]]
                check(old["arm"] == b["source_arm"] == "V", uid)
                for k in ("block_id", "at42", "J"):
                    check(old[k] == b["source_" + k], (uid, k))
                for k in (*params, "origin_step", "template", "xr_added_ms"):
                    check(old[k] == b[k], (uid, k))
                for k in ("source_block_id", "fork_tick", "stratum"):
                    check(row[k] == b[k] == str(arch[k]), (uid, k))
                check(row["J"] == row["measured_exit42"] == row["full_acceptance"] == "NA", uid)
                check(
                    row["prefix_exact_match"] == "1"
                    and float(row["prefix_max_abs_diff"]) == float(row["fork_max_abs_diff"]) == 0,
                    uid,
                )
            else:
                combined = int(row["at42"]) * int(row["measured_exit42"])
                check(combined == int(row["delivered_exit42"]), uid)
                check(combined * int(row["full_acceptance"]) == int(row["J"]), uid)
        cost = sum(float(r["cost_s"]) for r in rows)
        elapsed += cost
        interval = (datetime.fromisoformat(meta["finished_utc"]) - start).total_seconds()
        clock[stage] = dict(
            cost_s=round(cost, 3),
            elapsed_since_open_s=round(interval, 3),
            cumulative_excess_s=round(elapsed - interval, 3),
            ticket_bounds=[meta["first_ticket_utc"], meta["last_ticket_utc"]],
        )
    check(len(unique) == len(tickets) == len(physical) == 412, "index digest counts")
    return data, audit, clock


def group(rows):
    blocks = defaultdict(dict)
    for r in rows:
        x = blocks[r["block_id"]]
        check(r["arm"] not in x, r["run_id"])
        x[r["arm"]] = r
    return dict(blocks)


def paired(blocks, test, control, field):
    pairs = [(b[test][field], b[control][field]) for b in blocks.values()]
    known = [(int(t), int(c)) for t, c in pairs if "NA" not in (t, c)]
    wins = known.count((1, 0))
    losses = known.count((0, 1))
    n = wins + losses
    p = min(1, 2 * sum(comb(n, i) for i in range(min(wins, losses) + 1)) / 2**n)
    return dict(
        n=len(known),
        unknown=len(pairs) - len(known),
        control=sum(c for t, c in known),
        candidate=sum(t for t, c in known),
        W=wins,
        ties=len(known) - n,
        L=losses,
        pp=round(100 * (wins - losses) / len(known), 4) if known else None,
        p_exact=p if known else None,
    )


def phase(rows):
    out = {}
    for parity, label in enumerate(("even", "odd")):
        vs = [r for r in rows if r["arm"] == "V" and int(r["relative_rl_phase"]) % 2 == parity]
        out[label] = dict(
            n=len(vs),
            midgap=sum(r["abort_reason"] == "unrecoverable_midgap_floor_drop" for r in vs),
            at42=sum(int(r["at42"]) for r in vs),
            J=sum(int(r["J"]) for r in vs),
        )
    return out


def late_failures(rows):
    groups = defaultdict(list)
    for r in rows:
        if (
            r["at42"] != "0"
            or r["final_phase"] not in ("RELEASE", "RETRACT")
            or float(r["final_xy_mm"]) > 15
        ):
            continue
        d = r["last_detach_ms"]
        s = r["last_settled_ms"]
        if d == "NA":
            reason = "detach_NA"
        elif s != "NA" and int(s) >= int(d) + 200:
            reason = "post_detach_settled_but_failed_at42"
        elif int(d) > 41800:
            reason = "under_200ms"
        else:
            reason = "no_subsequent_qualifying_window"
        groups[reason].append(r["block_id"] + "/" + r["arm"])
    return dict(groups)


def power(n, delta, d=33 / 96):
    """Independent pairs, Pr(discordance)=d. Integrate exact rejection over discordant count."""
    q = (1 + delta / d) / 2
    total = 0.0
    for k in range(n + 1):
        mass = comb(n, k) * d**k * (1 - d) ** (n - k)
        if mass < 1e-17:
            continue
        cdf = 0
        for i in range(k // 2 + 1):
            coef = comb(k, i)
            cdf += coef
            if 40 * cdf > 2**k:
                break
            total += mass * coef * (q**i * (1 - q) ** (k - i) + q ** (k - i) * (1 - q) ** i)
    return round(total, 5)


def onset_regions(root, history):
    rows = table(
        root / "reports/r46c/onsets.csv",
        "b3e893d2f440721f0f57373e0f36d2d33c6b489486874b6e08734c84dbeb8cf6",
    )
    sources = {r["block_id"]: r for r in history if r["arm"] == "V"}
    check(len(sources) == len(rows) == len({r["block"] for r in rows}), "onset coverage")
    for r in rows:
        src = sources[r["block"]]
        check(src["order"] == r["order"] and r["arm"] == "V", r["block"])
        midgap = src["abort_reason"] == "unrecoverable_midgap_floor_drop"
        check(midgap == bool(r["edge_floor_region"]), r["block"])
    starts = [r for r in rows if r["sl_delay_ms"]]
    side = [r for r in rows if r["edge_floor_region"] == "A_side"]
    return dict(
        starts=len(starts),
        no_pad_before_A=sum(int(r["sl_no_pad_ms"]) < int(r["sl_support_a_ms"]) for r in starts),
        relift_A=sum(bool(r["a_relift_ms"]) for r in starts),
        A_side=len(side),
        side_max_y_mm=max(float(r["edge_max_y_until_floor"]) for r in side),
        gap=[r["block"] for r in rows if r["edge_floor_region"] == "gap"],
        different_anchor=[r["block"] for r in rows if r["status"] == "different_anchor"],
    )


def review(root):
    hist = {}
    for name, sha in HISTORY.items():
        tag, stage = name.split("/")
        hist[name] = table(root / f"reports/{tag}/ledgers/{stage}.csv", sha)
    data, audit, clock = validate(root, hist["r44/G2"])
    comparisons = {}
    for name, test, control in (
        ("r42b/C", "V", "B"),
        ("r43/C", "R2", "B"),
        ("r43/M", "R2", "V"),
        ("r44/G2", "V", "B"),
        ("r44/G2", "R2", "V"),
        ("M", DS, "V"),
        ("M", DS, CAP),
        ("M", CAP, "V"),
        ("T", DS, "V"),
    ):
        blocks = group((hist | data)[name])
        comparisons[f"{name} {test}-{control}"] = {
            f: paired(blocks, test, control, f) for f in ("at42", "J")
        }
    blocks = group(data["M"])
    triggered = {k: b for k, b in blocks.items() if b[DS]["r45_early_close"] == "1"}
    check(set(triggered) == {r["block_id"] for r in audit["stage_m_ec_triggers"][DS]}, "DS events")
    diff = {}
    for pair, values in audit["stage_m_pairs_and_first_divergence"].items():
        test, control = pair.split("_vs_")
        details = values["win_details"] + values["loss_details"]
        for key, win in (("win_details", True), ("loss_details", False)):
            ids = [r["block_id"] for r in values[key]]
            check(
                len(ids) == len(set(ids))
                and set(ids)
                == {
                    k
                    for k, b in blocks.items()
                    if int(b[test]["at42"]) - int(b[control]["at42"]) == (1 if win else -1)
                },
                pair,
            )
        ticks = [r["first_drive_diff_tick"] for r in details]
        diff[pair] = dict(
            discordant=len(details),
            reported_prior=sum(bool(r["diverged_before_intervention"]) for r in details),
            first_tick_range=[min(ticks), max(ticks)],
        )
    d = group(data["D"])
    post = group(audit["stage_d_16x4_audit"])
    check(set(post) == set(d), "D groups")
    censored = {}
    for k, b in d.items():
        for arm, r in b.items():
            a = post[k][arm]
            check(a["run_id"] == r["run_id"] and a["at42"] == int(r["at42"]), r["run_id"])
            check(
                a["posthoc_delivered_exit42_indep"]
                == a["at42"] * a["posthoc_measured_exit42_indep"],
                r["run_id"],
            )
        if all(b[t]["final_phase"] == "DESCEND_PLACE" for t in ("V", DS)):
            censored[k] = {}
            for t in ("V", DS):
                a = post[k][t]
                entered = a["ph_start"]["DESCEND_PLACE"]
                duration = a["ph_dur_ms"]["DESCEND_PLACE"]
                check(duration == (4200 - entered) * 10, k)
                censored[k][t] = dict(start_tick=entered, observed_ms=duration)
    exits = "posthoc_delivered_exit42_indep"
    by_arm = {}
    for stage, rows in data.items():
        for arm in sorted({r["arm"] for r in rows}):
            selected = [r for r in rows if r["arm"] == arm]
            by_arm[stage + "/" + arm] = {"n": len(selected)}
            for field in (
                "at42",
                "delivered_exit42",
                "J",
                "r45_early_close",
                "safety_stop",
                "collision",
                "false_public",
                "integrity_fault",
            ):
                if field in selected[0] and all(r[field] != "NA" for r in selected):
                    by_arm[stage + "/" + arm][field] = sum(int(r[field]) for r in selected)
            if stage == "D":
                by_arm[stage + "/" + arm][exits] = sum(b[arm][exits] for b in post.values())
    return dict(
        source=PIN,
        unique_public_ids=412,
        clock=clock,
        arm_totals=by_arm,
        pairs=comparisons,
        R44_V_onset_projection=onset_regions(root, hist["r44/G2"]),
        V_by_relative_phase={
            k: phase(rows) for k, rows in (("r44/G2", hist["r44/G2"]), ("M", data["M"]))
        },
        M_DS_triggered_descriptive_only={
            f: {k: v for k, v in paired(triggered, DS, "V", f).items() if k != "p_exact"}
            for f in ("at42", "J")
        },
        M_reported_divergence=diff,
        M_close_to_goal_failures=late_failures(data["M"]),
        D_DS_minus_V=paired(d, DS, "V", "at42"),
        D_DS_minus_cap=paired(d, DS, CAP, "at42"),
        D_DS_wins_with_posthoc_exit={
            k: b[DS][exits] for k, b in post.items() if b[DS]["at42"] > b["V"]["at42"]
        },
        D_both_right_censored=censored,
        planning_power={
            str(n): {str(delta): power(n, delta) for delta in (0.06, 0.08)} for n in (128, 512, 800)
        },
    )


if __name__ == "__main__":
    print(json.dumps(review(Path(sys.argv[1])), indent=2, sort_keys=True))
