"""Post-hoc same-prefix decisions only. Never claim a counterfactual physical result."""

from collections import Counter

from run_wbc_harness import grade
from wbc_ledger import ROOT, check, log, need, read, sha, write_json
from wbc_prefix import interact
from wbc_report import save, verdict

from rua.evaluation.r1 import restarts
from rua.evaluation.record import run_dir


def compare():
    s = check()
    need(s["gates"].get("F0") == "CLOSED" and s["gates"].get("R0") == "SEALED", "close first")
    out = run_dir(ROOT, "decisions")
    rows, endpoints = [], []
    for item in log():
        if item["kind"] != "finish" or not item.get("run"):
            continue
        folder = ROOT / "runs" / item["run"]
        for file, h in read(folder / "hashes.json").items():
            need(sha(folder / file) == h, file)
        if item["slot"].startswith("F0-"):
            endpoints.append(read(folder / "metrics.json"))
        start = None
        for arm in ("A", "B"):
            dest = out / (item["slot"] + arm)
            interact(folder, dest, dict(condition="stale", arm=arm, phase="counterfactual"))
            raw = read(dest / "observation.json")
            need(not raw["live"] and raw["steps"] == raw["publishers"] == 0, "read only")
            witness = grade(folder, dest)
            current = (raw["request"], raw["trigger_seq"], raw["started"], witness["initial"])
            if start is not None:
                need(current == start, "inconsistent prefixes")
            start = current
            rows.append(
                dict(
                    live=False,
                    slot=item["slot"],
                    original_status=item["status"],
                    run=item["run"],
                    arm=arm,
                    **verdict(dest, witness),
                )
            )
    save(out / "decisions.csv", rows)
    pairs = restarts(endpoints)
    save(
        out / "dispersion.csv",
        [
            dict(
                a=p["a"],
                b=p["b"],
                status=p["status"],
                arm_rad=float(p["arm_rad"]),
                **{k + "_mm": v for k, v in p["xyz_mm"].items()},
            )
            for p in pairs
        ],
    )
    report = dict(
        scope="post hoc, one-way replay using logged time, no physical endpoints or new trials",
        A_reject=sum(r["correct_stale_reject"] for r in rows if r["arm"] == "A"),
        B_reacquire=sum(r["success"] for r in rows if r["arm"] == "B"),
        pairs=len(rows) // 2,
        F0_pairwise_counts=Counter(p["status"] for p in pairs),
    )
    write_json(out / "summary.json", report)
    print(out, report)


if __name__ == "__main__":
    compare()
