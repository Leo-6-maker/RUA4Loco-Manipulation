"""Original-host R36 sources calibration. CPU only. Run at the detached E root.

PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -B tests/r36_joint/history_night.py

No launch, XR, consumption or locking code. The coordinator serializes heavy I/O.
Private temporary files only stage pinned Git source and anonymous old verdicts.
"""

import argparse
import csv
import hashlib
import io
import json
import runpy
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

A = "a614740bacc8ec641f329bbf538db3e7d5f4ccd5"
B = "d98116924d6a40409aaf771e6c9e65cf9da667de"
GATE = "041a27f22999d2f000b165526c8cb35815063980"
A3 = "18a96c3b30bb6414b680cab144f81f42b4324f35"
V6 = "16bd249fe1731d9f055b414cc6d33dd229ad19da"
RA, RB, R3 = "reports/r36a/g1/", "reports/r36b/g1/", "reports/r35a/a3/"
H = Path.home()
A_RUNS = H / "rua-outputs/r35a/a3_v1_20261226/runs"
SCREEN = H / "rua-outputs/r35a/t1_s2_v1_20261226/runs"
B_RUNS = H / "rua-experiments/r35b"
AUDIT = "research/r36a/g1/audit_a3_readonly.py"


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def git(*args):
    return subprocess.check_output(["git", "--no-replace-objects", *args])


def blob(rev, name):
    return git("cat-file", "blob", rev + ":" + name)


def table(data):
    return list(csv.DictReader(io.StringIO(data.decode("utf-8"))))


def manifest(rev, name, expected):
    data = blob(rev, name)
    check(sha(data) == expected, name)
    return json.loads(data)


def sources():
    a = manifest(
        A, RA + "manifest.json", "857fdeaa9f929bcf13983c3cd230819a2a1178f49747b3fb83bd9b0cad4b5266"
    )
    b = manifest(
        B, RB + "manifest.json", "eb6e16760f96c06d2d2bdc226a674c05c48878de5fb00786e9eca2b4edae78f8"
    )
    m = manifest(
        A3,
        R3 + "a3_manifest.json",
        "391280af4b06efac4651199450837738323a920f9a4589731b55f6def3cdc1ca",
    )
    v = manifest(V6, "research/r35a/a3/a3_lock_manifest.json", m["a3_lock_manifest_sha256"])
    check(a["main_gate_sha"] == b["main"] == GATE, "common protocol")
    check(m["execution_sha"] == V6 and m["executed_cells"] == 8, "wrong A3")
    index = json.loads(Path("reports/r36_joint/sources.json").read_bytes())
    check((index["A"], index["B"]) == (A, B), "wrong provenance")
    a_files = a["code_sha256"] | {RA + k: s for k, s in a["files_sha256"].items()}
    checked = {}
    for rev, entries in (
        (A, a_files),
        (B, b["sha256"]),
        (A3, {R3 + k: s for k, s in m["files_sha256"].items()}),
        (V6, v["locked_files_sha256"]),
    ):
        for path, digest in entries.items():
            raw = blob(rev, path)
            check(sha(raw) == digest, path)
            if rev == B or (rev == A and path in index["imports"]):
                check(Path(path).read_bytes() == raw, "checkout differs " + path)
            if rev == A and path in index["imports"]:
                ref = index["imports"][path]
                check(
                    ref["sha256"] == digest
                    and git("rev-parse", rev + ":" + path).decode().strip() == ref["git_blob"],
                    "Git blob " + path,
                )
        checked[rev] = dict(
            files=len(entries), digest=sha(json.dumps(entries, sort_keys=True).encode())
        )
    check(len(index["imports"]) == 5 and index["imports"].keys() <= a_files.keys(), "A imports")
    return dict(
        verified=checked,
        imported=index["imports"],
        protocol=GATE,
        a_manifest=sha(blob(A, RA + "manifest.json")),
        b_manifest=sha(blob(B, RB + "manifest.json")),
        a3_manifest=sha(blob(A3, R3 + "a3_manifest.json")),
        a3_lock=m["a3_lock_manifest_sha256"],
    )


def stage(tmp):
    paths = [
        AUDIT,
        R3 + "episodes_a3.csv",
        *(
            "research/r35a/" + p + ".py"
            for p in (
                "scoring35a_v2",
                "scoring35a_v3",
                "a2_cf/scoring_a2_cf",
                "a2_audit/scoring_a2_v5",
                "a3/scoring_a3_v6",
            )
        ),
    ]
    digest = {}
    for name in paths:
        dest = tmp / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        data = blob(A if name == AUDIT else A3 if name.startswith(R3) else V6, name)
        dest.write_bytes(data)
        digest[name] = sha(data)
    audit = runpy.run_path(str(tmp / AUDIT))
    scorer = runpy.run_path(str(tmp / paths[-1]))
    for name in paths[2:-1]:
        mod = sys.modules[Path(name).stem]
        check(Path(mod.__file__).resolve() == tmp / name, "foreign historical scorer")
    return audit["run_a3_readonly_audit"], scorer, digest


def window(states, end, goal):
    w = states[end - 100 : end]
    check(np.array_equal(w[:, 0], np.arange(end - 100, end)), "short window")
    distances = np.hypot(w[:, 49] - goal[0], w[:, 50] - goal[1])
    speed = np.hypot(np.hypot(w[:, 56], w[:, 57]), w[:, 58])
    qualifies = (
        (w[:, 61] == 4) & (w[:, 59] == 0) & (w[:, 4] == 15) & (distances <= 0.015) & (speed < 0.015)
    )
    return dict(
        end=end,
        qualified=int(qualifies.sum()),
        max_xy_mm=float(distances.max() * 1000),
        max_speed_mm_s=float(speed.max() * 1000),
    )


def independent(phys, fork, end, goal):
    """Physical evidence without the V6 branch label, report or action whitelist."""
    s = phys["states"]
    check(np.array_equal(s[:, 0], np.arange(len(s))) and np.isfinite(s[:, :63]).all(), "states")
    w = window(s, end, goal)
    grips = [e for e in phys["events"] if fork <= e["step"] < end and e["event"] == "grip"]
    for close in (e["step"] for e in grips if e["grip"] < 0.020):
        # The next effective opening bounds the post-fork lift search.
        opened = next((e["step"] for e in grips if e["step"] > close and e["grip"] >= 0.035), None)
        if opened is None:
            continue
        carry = s[close:opened]
        lift = np.flatnonzero((carry[:, 59] == 3) & (carry[:, 61] == 0) & (carry[:, 51] >= 0.580))
        loss = np.flatnonzero(s[opened:end, 59] == 0)
        if len(lift) and len(loss):
            lifted = close + int(lift[0])
            detached = opened + int(loss[0])
            if np.all(s[lifted:opened, 59] > 0) and detached <= end - 100:
                return w, [close, lifted, opened, detached]
    return w, None


def old_cell(scorer, cell, state, row, hom, strict):
    name = cell["cell_id"]
    folder = A_RUNS / name
    report = json.loads((folder / "agent_report.json").read_bytes())
    intent = json.loads((folder / "intent.json").read_bytes())
    fork = state["fork_k"]
    t = state["fork_tick"]
    goal = state["public_task"]["slot_b_xy"]
    for k in ("origin_step", "fork_tick", "fork_k", "phase", "shift", "public_task"):
        check(intent[k] == state[k], name + " " + k)
    check(all(intent[k] == report[k] == v for k, v in cell.items()), name + " intent")
    check(report["plant_rc"] == 0 and report["safety_stop_seen"] is False, name + " exit")
    check(report["fork_tick_actual"] == t and report["active_slot_b_xy"] == goal, name + " goal")
    check(
        (folder / "disturbances.txt").read_text().splitlines() == state["disturbances"],
        name + " script",
    )
    [slip] = [
        r for r in table((folder / "disturbance_log.csv").read_bytes()) if r["kind"] == "GRIP_SLIP"
    ]
    fields = (
        "dur_steps",
        "trigger_abs_step",
        "first_active_abs_step",
        "last_active_abs_step",
        "actual_active_steps",
    )
    duration, trigger, first, last, steps = (int(slip[k]) for k in fields)
    check(
        slip["fired"] == "1"
        and (duration, first, last, steps) == (210, trigger + 1, trigger + 209, 209),
        name + " slip",
    )
    phys = scorer["extract_anonymous_physics_v6"](folder)
    check(
        phys["origin_step"] == state["origin_step"] == fork - 5 * t and not phys["safety_stops"],
        name + " origin",
    )
    end = phys["origin_step"] + 21000
    w, chain = independent(phys, fork, end, goal)
    delivery = w["qualified"] == 100 and chain is not None
    claim = None
    credible = False
    if report["claimed_success"]:
        ct = report["done_tick"]
        check(0 <= ct <= 4200, name + " claim timing")
        claim, prior = independent(phys, fork, phys["origin_step"] + 5 * ct, goal)
        credible = delivery and claim["qualified"] == 100 and prior is not None
    branch = cell["branch"]
    action = "ARM" if branch == "orig_H1" else branch
    score = scorer["score_a3_episode_v6"](
        phys,
        target_slot_xy=goal,
        report=report,
        fork_tick=t,
        branch=branch,
        initial_action=action,
        phase=state["phase"],
        shift=state["shift"],
    )
    for key in (
        "origin_step",
        "fork_tick",
        "fork_k",
        "branch",
        "initial_action",
        "integrity_ok",
        "event_clock_consistent",
        "event_epoch_consistent",
        "event_cid_consistent",
        "deadline_compliance_ok",
        "at42",
        "primary_phys_delivery_42",
        "claim_tick",
        "claim_evidence_status",
        "final_credible_delivery_42",
        "active_recovery_chain_complete_42",
        "close_grip_k",
        "lift_free_z580_k",
        "open_grip_k",
        "release_free_k",
        "first_100step_stable_place_k",
        "evidence_sha256",
        "v6_vs_v5_diff",
    ):
        check(row[key] == ("" if score[key] is None else str(score[key])), name + " " + key)
    check(
        score["primary_phys_delivery_42"] is delivery
        and score["final_credible_delivery_42"] is credible,
        name + " independent verdict",
    )
    check(
        score["at42"] == (w["qualified"] == 100)
        and score["active_recovery_chain_complete_42"] == (chain is not None),
        name + " window/chain",
    )
    decisions = [q for q in report["decisions"] if q["tick"] == t]
    if branch == "orig_H1":
        check(
            [q["choice"] for q in decisions] == ["attempt_regrasp_b", "arm_only"]
            and decisions[0]["t_need"] == 10.8,
            name + " erratum",
        )
    # Match the public deterministic projections in addition to the full feed, proposal and event bytes.
    hashes = {
        k: sha((folder / k).read_bytes())
        for k in (
            "states.bin",
            "ticks.bin",
            "agent_report.json",
            "markers.csv",
            "intent.json",
            "disturbance_log.csv",
            "fork_checkpoint_agent_immutable.json",
            "agent_stream_proj.csv",
            "disturbances.txt",
            "feed_raw_52d.bin",
            "proposals_raw_12d.bin",
            "events.csv",
        )
    }
    for filename, key in (
        ("feed_raw_52d.bin", "feed_raw_sha256"),
        ("proposals_raw_12d.bin", "proposals_raw_sha256"),
        ("events.csv", "events_csv_sha256"),
    ):
        check(hashes[filename] == strict[key], name + " " + filename)
    check(
        sha(phys["states"][:fork, :63].tobytes()) == state["prefix_sha256"] == hom["prefix_sha256"],
        name + " prefix",
    )
    check(
        hashes["fork_checkpoint_agent_immutable.json"]
        == state["fsm_snapshot_sha256"]
        == hom["fsm_snapshot_sha256"],
        name + " snapshot",
    )
    for key, raw, col in (
        ("feed_52d_masked_sha256", "feed_raw_52d", 3),
        ("proposals_12d_masked_sha256", "proposals_raw_12d", 8),
    ):
        projected = phys[raw].copy()
        check(len(projected) == 4400 and np.isfinite(projected).all(), name + " malformed stream")
        projected[:, col] = 0
        check(sha(projected.tobytes()) == hom[key] == report[key], name + " " + key)
    return dict(
        run_id=name,
        branch=branch,
        hashes=hashes,
        states63=row["evidence_sha256"],
        masked_feed=hom["feed_52d_masked_sha256"],
        masked_proposals=hom["proposals_12d_masked_sha256"],
        choice=[q["choice"] for q in decisions],
        fork_k=fork,
        goal=goal,
        physical=delivery,
        credible=credible,
        claim_window=claim,
        terminal=w,
        chain=chain,
        claim_status=score["claim_evidence_status"],
        stable_end=score["first_100step_stable_place_k"],
        g1_caller_received=None,
        slip=dict(configured=duration, trigger=trigger, active=[first, last + 1], covered=steps),
        events=strict["plant_events_count"],
        ticks=strict["n_ticks"],
        param_err=strict["max_param_err"],
        old_drive_proxies={k: strict[k + "_driven"] for k in ("submit", "walk", "grip")},
    )


def a3(tmp, auditor, scorer):
    spec = json.loads(blob(V6, "research/r35a/a3/a3_approval.json"))
    states = {s["candidate_id"]: s for s in spec["states"]}
    eps = tmp / (R3 + "episodes_a3.csv")
    raw = auditor(a3_runs_dir=A_RUNS, screen_runs_dir=SCREEN, a3_episodes_csv=eps)
    check(
        raw["archive_available"]
        and raw["all_strict_raw_pass"]
        and raw["all_driven_ok"]
        and raw["all_screen_comparisons_exact"],
        "original A replay",
    )
    check(
        raw["screen_manifest"]
        == json.loads(blob(A, RA + "a3_screen_manifest.json"))["screen_archives"],
        "screen seal",
    )
    cells = []
    for c, row, h, p, observed in zip(
        spec["cells"],
        table(eps.read_bytes()),
        table(blob(A3, R3 + "homology_and_parity_a3.csv")),
        table(blob(A, RA + "a3_readonly.csv")),
        raw["rows"],
        strict=True,
    ):
        check(c["cell_id"] == row["run_id"] == p["run_id"] == h["cell_id"], "A3 identity")
        check({k: str(v) for k, v in observed.items()} == p, "A3 public row " + p["run_id"])
        cells.append(old_cell(scorer, c, states[c["candidate_id"]], row, h, observed))
    check(
        len(cells) == 8
        and sum(r["physical"] for r in cells) == 6
        and sum(r["credible"] for r in cells) == 2,
        "A3 primary",
    )
    for i in (0, 4):
        one, two = cells[i : i + 2]
        check(
            (one["branch"], two["branch"]) == ("orig_H1", "ARM")
            and all(one[k] == two[k] for k in ("states63", "masked_feed", "masked_proposals")),
            "H1/ARM parity",
        )
    return dict(
        cells=cells,
        screen=raw["screen_manifest"],
        endpoint_flips=0,
        caveats=[
            "V2 endpoint_flip_detected was a constant. Recomputed V6 and label-free chain/window here.",
            "H1 chose ARM in both states at a 10.8 s threshold. Neither was a refused recovery.",
            "Drive proxies do not establish the exact first actuator step. Historical direct IPC had no G1 receipt.",
        ],
    )


def b_history():
    from research.r36b.g1 import archives

    audit = archives.recount(B_RUNS / "run-b43-xAYlNrA7", B_RUNS / "g3-ce7f2a28-run")
    stream = io.StringIO()
    archives.write_table(audit, stream)
    hashes = {}
    for name, raw in (
        ("history.csv", stream.getvalue()),
        ("history.json", json.dumps(audit, sort_keys=True, allow_nan=False, indent=2) + "\n"),
    ):
        check(raw.encode() == blob(B, RB + name), "B recount " + name)
        hashes[name] = sha(raw.encode())
    cells = []
    for trial in audit["trials"]:
        row = trial["summary"]
        check(
            trial["first_difference"] is None
            and all(v is None for k, v in row.items() if k.startswith("g1_")),
            "incompatible old receipt",
        )
        cells.append(
            dict(
                summary=row,
                seal=trial["seal"],
                physical_sha256=trial["physical_sha256"],
                checked=trial["old_check_sha256"],
                sources=trial["physical"]["sources"],
            )
        )
    totals = {
        k: sum(x["summary"][k] for x in cells)
        for k in (
            "physical",
            "credible",
            "compatible_full",
            "drive",
            "inferred",
            "rejected",
            "withdrawn",
            "feed",
        )
    }
    check(
        len(cells) == 13
        and totals
        == dict(
            physical=13,
            credible=13,
            compatible_full=9,
            drive=250,
            inferred=903,
            rejected=4,
            withdrawn=6,
            feed=55380,
        ),
        "B totals",
    )
    return dict(
        cells=cells,
        totals=totals,
        hashes=hashes,
        matrix=audit["matrices"],
        caveats=[
            "Four known busy disqualifications. All 13 lack the independent G1 caller chain.",
            "Recovery queries today cannot prove historical receipt or public false success.",
        ],
    )


def collect(sources_only=False):
    result = dict(
        manifests=sources(),
        physical_starts=0,
        mode="sources_only" if sources_only else "original_host",
    )
    with TemporaryDirectory(prefix="r36-history-") as work:
        tmp = Path(work).resolve()
        auditor, scorer, result["staged_sha256"] = stage(tmp)
        if not sources_only:
            result["a3"] = a3(tmp, auditor, scorer)
    if not sources_only:
        result["b"] = b_history()
        result["metrics"] = dict(
            a3_readonly=len(result["a3"]["cells"]), b_history=len(result["b"]["cells"])
        )
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--sources-only", action="store_true")
    print(
        json.dumps(
            collect(cli.parse_args().sources_only), sort_keys=True, allow_nan=False, indent=2
        )
    )
